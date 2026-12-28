"""Offline file handling contracts. No application service or real documents required."""
import asyncio
import tempfile

import pytest
from starlette import formparsers
from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect

from src import react_api, store_import_mapping


@pytest.mark.parametrize("outcome", ["complete", "interrupted", "invalid record"])
def test_attachment_spool_closed(monkeypatch, outcome):
    opened = []

    def track(*args, **kwargs):
        file = tempfile.SpooledTemporaryFile(*args, **kwargs)
        opened.append(file)
        return file

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", track)
    content = b"fictional report"
    record = b"[]" if outcome == "invalid record" else b"{}"

    class MultipartForm:
        headers = Headers({"Content-Type": "multipart/form-data; boundary=fixture"})

        async def stream(self):
            yield (b'--fixture\r\nContent-Disposition: form-data; name="record"\r\n\r\n'
                   + record + b'\r\n--fixture\r\nContent-Disposition: form-data; '
                   b'name="attachment"; filename="sample.pdf"\r\n'
                   b'Content-Type: application/pdf\r\n\r\n' + content)
            # Exercise the rolled-to-disk path without allocating a large document.
            assert len(opened) == 1
            opened[0].rollover()
            if outcome == "interrupted":
                raise ClientDisconnect()
            yield b"\r\n--fixture--\r\n"

    request = react_api.operation_upload_payload(MultipartForm())
    if outcome == "complete":
        assert asyncio.run(request) == ({}, ("sample.pdf", content))
    elif outcome == "interrupted":
        with pytest.raises(ClientDisconnect):
            asyncio.run(request)
    else:
        with pytest.raises(react_api.ApiError) as error:
            asyncio.run(request)
        assert error.value.status == 400
    assert len(opened) == 1 and opened[0].closed


def test_interrupted_mapping_save_preserves_original(tmp_path, monkeypatch):
    monkeypatch.setattr(store_import_mapping, "PATTERN_DIRECTORY", tmp_path)
    save = store_import_mapping.save_local_store_pattern
    save("fp_demo", "fixture", {"store_number": "Unit"}, "stores")
    folder = tmp_path / "fp_demo"
    target, = folder.iterdir()
    original = target.read_bytes()

    def interrupt(*args):
        raise OSError("Simulated local write interruption")

    monkeypatch.setattr(store_import_mapping.os, "replace", interrupt)
    with pytest.raises(OSError):
        save("fp_demo", "fixture", {"store_number": "Unit ID"}, "stores")
    assert list(folder.iterdir()) == [target]
    assert target.read_bytes() == original
