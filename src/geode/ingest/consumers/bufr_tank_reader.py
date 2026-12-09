import datetime
import logging
import os

from geode.configs.geode_config import geode_config
from geode.configs.table_a_mapping import (
    BufrTankInfo,
    UnmappedBufrTankError,
    table_a_mapping,
    unmapped_bufr_tank_info,
)
from geode.ingest import ingestors

logger = logging.getLogger(__name__)

IngestorPrefix = "bufr_tank"


class BufrTankConfigError(ValueError):
    """Raised when geode.yaml has no usable ``bufr_tank`` section, or when tank
    files were found but no decoder is registered for them."""


class RestrictedBufrTankError(PermissionError):
    """Raised when a restricted tank is requested without opting in."""


class BufrTankReader:
    """Consume NCEP BUFR tanks of the form ``{root}/YYYYMMDD/bAAA/xxBBB``."""

    def __init__(self):
        if geode_config.bufr_tank is None:
            raise BufrTankConfigError(
                "No 'bufr_tank' section in geode.yaml; add bufr_tank.root_path to read BUFR tanks"
            )
        self.config = geode_config.bufr_tank
        self._mpi_app = None

    def get_bufr_tank_info(self, tank_id: str) -> BufrTankInfo:
        """Resolve a ``bAAA/xxBBB`` BUFR tank ID and enforce the restricted-data policy.

        Unmapped BUFR tanks raise ``UnmappedBufrTankError`` unless ``bufr_tank.allow_unmapped``
        is set, in which case they get a ``bAAA_xxBBB`` dataset name.
        """
        try:
            info = table_a_mapping.get(tank_id)
        except UnmappedBufrTankError as error:
            if not self.config.allow_unmapped:
                raise UnmappedBufrTankError(
                    f"{error}; add it to the mapping or set "
                    "bufr_tank.allow_unmapped: true in geode.yaml"
                ) from error
            info = unmapped_bufr_tank_info(tank_id)
            logger.warning(
                f"BUFR tank '{info.tank_id}' is not in {table_a_mapping.mapping_path}; "
                f"using fallback dataset name '{info.dataset}'"
            )

        if info.restricted and not self.config.include_restricted:
            raise RestrictedBufrTankError(
                f"BUFR tank '{info.tank_id}' ({info.dataset}) is restricted; set "
                "bufr_tank.include_restricted: true in geode.yaml to ingest it"
            )
        return info

    def get_file_paths(
        self, tank_id: str, start_date: datetime.datetime, end_date: datetime.datetime
    ) -> list[str]:
        """Return existing tank files for each day in [start_date, end_date]."""
        file_paths = []
        day = start_date
        while day <= end_date:
            path = self.config.get_file_path(tank_id, day)
            if os.path.isfile(path):
                file_paths.append(path)
            else:
                logger.info(f"No BUFR tank file for {tank_id} on {day:%Y%m%d}: {path}")
            day += datetime.timedelta(days=1)
        return file_paths

    def ingest(
        self, tank_id: str, start_date: datetime.datetime, end_date: datetime.datetime
    ) -> str:
        """Ingest a BUFR tank over a date range and return its dataset name."""
        info = self.get_bufr_tank_info(tank_id)
        file_paths = self.get_file_paths(info.tank_id, start_date, end_date)
        logger.info(
            f"BUFR tank {info.tank_id} -> dataset '{info.dataset}' "
            f"({info.format}); {len(file_paths)} file(s) found"
        )

        if not file_paths:
            return info.dataset

        ingestor_class = self._find_ingestor(info)
        if ingestor_class is None:
            raise BufrTankConfigError(
                f"No decoder registered for '{IngestorPrefix}/{info.tank_id}' or "
                f"'{IngestorPrefix}/{info.dataset}'; cannot ingest {len(file_paths)} "
                f"file(s). Add a mapping for {info.tank_id} to SPOC's tank/config"
            )

        # Decoding is serial (Parser.parse() without a communicator), so only rank 0
        # reads and writes; other ranks would duplicate appends to the same lake.
        rank, size = self._init_mpi()
        if rank != 0:
            return info.dataset
        if size > 1:
            logger.warning(
                f"BUFR tank ingest is serial; {size - 1} other MPI rank(s) stay idle"
            )

        for file_path in file_paths:
            ingestor = ingestor_class(info)
            ingestor.process(file_path)

        return info.dataset

    @staticmethod
    def _find_ingestor(info: BufrTankInfo) -> type | None:
        """Prefer a tank-specific ingestor, then fall back to a per-dataset one."""
        registered = ingestors.directory()
        for key in (info.tank_id, info.dataset):
            ingestor_id = f"{IngestorPrefix}/{key}"
            if ingestor_id in registered:
                return ingestors.make(ingestor_id)
        return None

    def _init_mpi(self) -> tuple[int, int]:
        """Start the bufr MPI app if needed and return (rank, size) of the world."""
        # Deferred so mapping/path resolution works without starting the bufr MPI app
        import bufr

        if self._mpi_app is None:
            import sys

            self._mpi_app = bufr.mpi.App(sys.argv)
        comm = bufr.mpi.Comm("world")
        return comm.rank(), comm.size()
