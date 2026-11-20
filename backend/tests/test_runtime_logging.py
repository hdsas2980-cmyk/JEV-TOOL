import logging

from jev_workspace.runtime_logging import configure_runtime_logging


def test_service_log_rotates_and_keeps_bounded_backups(tmp_path):
    path = configure_runtime_logging(tmp_path, max_bytes=256, backup_count=2, redirect_streams=False)
    logger = logging.getLogger("jev_workspace.rotation_test")
    for index in range(80):
        logger.info("rotation-line-%03d-%s", index, "x" * 40)
    for handler in logging.getLogger().handlers:
        handler.flush()
    assert path.is_file()
    assert (path.parent / "service.log.1").is_file()
    assert len(list(path.parent.glob("service.log*"))) <= 3
