"""
Tests that JSONStorage replaces its database file in one step, so an
interrupted write never leaves a partial or corrupted file behind.
"""
import json
import os
import stat
import sys

import pytest  # type: ignore

from tinydb.storages import JSONStorage

PREVIOUS = {
    '_default': {
        str(i): {'value': 'x' * 50} for i in range(1, 21)
    }
}
NEW = {'_default': {'1': {'value': 'y'}}}

PREVIOUS_TEXT = json.dumps(PREVIOUS)
NEW_TEXT = json.dumps(NEW)


def _read_text(path):
    with open(path) as handle:
        return handle.read()


def _write_previous(path):
    storage = JSONStorage(path)
    storage.write(PREVIOUS)
    storage.close()
    assert _read_text(path) == PREVIOUS_TEXT


def test_interrupted_write_leaves_previous_file_whole(tmp_path, monkeypatch):
    """TD-1: a crash before the new contents are synced leaves a whole file."""
    path = str(tmp_path / 'db.json')
    _write_previous(path)

    def crash(fd):
        raise RuntimeError('simulated crash during write')

    storage = JSONStorage(path)
    monkeypatch.setattr(os, 'fsync', crash)
    try:
        with pytest.raises(RuntimeError):
            storage.write(NEW)
    finally:
        monkeypatch.undo()
        storage.close()

    assert _read_text(path) in (PREVIOUS_TEXT, NEW_TEXT)


def test_reader_during_write_sees_complete_file(tmp_path, monkeypatch):
    """TD-2: a reader opening the file mid-write sees a complete file."""
    path = str(tmp_path / 'db.json')
    _write_previous(path)

    real_fsync = os.fsync
    observed = []

    def observing_fsync(fd):
        observed.append(_read_text(path))
        real_fsync(fd)

    storage = JSONStorage(path)
    monkeypatch.setattr(os, 'fsync', observing_fsync)
    try:
        storage.write(NEW)
    finally:
        monkeypatch.undo()
        storage.close()

    assert observed
    assert all(text in (PREVIOUS_TEXT, NEW_TEXT) for text in observed), \
        observed
    assert _read_text(path) == NEW_TEXT


def test_finished_write_is_complete_when_reopened(tmp_path):
    """TD-3: every finished write is complete for a fresh reader and for the
    writing instance."""
    path = str(tmp_path / 'db.json')
    storage = JSONStorage(path)
    try:
        for data in (PREVIOUS, NEW, PREVIOUS):
            storage.write(data)

            reopened = JSONStorage(path)
            try:
                assert reopened.read() == data
            finally:
                reopened.close()

            assert storage.read() == data
    finally:
        storage.close()


def test_finished_write_leaves_no_stray_file(tmp_path):
    """TD-4: a completed write leaves only the database file."""
    path = str(tmp_path / 'db.json')
    storage = JSONStorage(path)
    storage.write(PREVIOUS)
    storage.write(NEW)
    storage.close()

    assert sorted(os.listdir(str(tmp_path))) == ['db.json']


@pytest.mark.skipif(sys.platform.startswith('win'),
                    reason='POSIX permission bits')
def test_failed_write_cleans_up_and_keeps_permissions(tmp_path, monkeypatch):
    """TD-5: saving keeps the file mode; a failed write leaves no stray
    file."""
    path = str(tmp_path / 'db.json')
    _write_previous(path)
    os.chmod(path, 0o640)

    storage = JSONStorage(path)
    try:
        storage.write(NEW)
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o640

        def crash(fd):
            raise RuntimeError('simulated crash during write')

        monkeypatch.setattr(os, 'fsync', crash)
        with pytest.raises(RuntimeError):
            storage.write(PREVIOUS)
        monkeypatch.undo()
    finally:
        monkeypatch.undo()
        storage.close()

    assert sorted(os.listdir(str(tmp_path))) == ['db.json']


def test_read_only_storage_refuses_writes(tmp_path):
    """TD-6: a read-only storage raises IOError and writes nothing."""
    path = str(tmp_path / 'db.json')
    _write_previous(path)

    storage = JSONStorage(path, access_mode='r')
    try:
        with pytest.raises(IOError):
            storage.write(NEW)
    finally:
        storage.close()

    assert _read_text(path) == PREVIOUS_TEXT
    assert sorted(os.listdir(str(tmp_path))) == ['db.json']
