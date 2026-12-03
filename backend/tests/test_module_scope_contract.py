"""Reviewed route boundaries; expand only alongside explicit requirements approval."""
import warnings

OCR = {
 '/v1/workspace/ocr/templates': {'get','post'}, '/v1/workspace/ocr/status': {'get'}, '/v1/workspace/ocr/logs': {'get'},
 '/v1/workspace/ocr/template-logs': {'get'}, '/v1/workspace/ocr/template-samples/test': {'post'},
 '/v1/workspace/ocr/template-parameters/reset': {'post'}, '/v1/workspace/ocr/recognitions': {'post'},
 '/v1/workspace/ocr/images/normalize': {'post'},
}
LEGACY_OCR = {'/v1/ocr/templates': {'get'}, '/v1/ocr/status': {'get'},
              '/v1/ocr/recognitions': {'post'}, '/v1/ocr/images/normalize': {'post'}}
ATTENDANCE = {}

NX = {'/v1/nx/id-cards/recognitions': {'post'},
      '/v1/nx/integration/external-executions': {'post'},
      '/v1/nx/integration/commands': {'get'}}


def test_frozen_route_surfaces(app):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',UserWarning)
        paths=app.openapi()['paths']
    for prefix,expected in [('/v1/ocr/',LEGACY_OCR),('/v1/workspace/ocr/',OCR),('/v1/attendance/',ATTENDANCE),('/v1/nx/',NX)]:
        assert {path:set(methods) for path,methods in paths.items() if path.startswith(prefix)}==expected
    assert not any(path.startswith(('/printing','/v1/kingdee/')) for path in paths)


def test_ocr_management_cannot_be_used_without_admin(client):
    for path in ['/v1/workspace/ocr/logs','/v1/workspace/ocr/template-logs']:
        assert client.get(path).status_code==401
    for path in ['/v1/workspace/ocr/template-parameters/reset','/v1/workspace/ocr/templates']:
        assert client.post(path,json={}).status_code==401
