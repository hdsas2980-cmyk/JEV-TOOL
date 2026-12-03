import base64
import json
import os
from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from jev_workspace.core.domain.models import (
    CardSide,
    RecognitionResult,
    RecognitionStatus,
)
from jev_workspace.core.vision.geometry import normalize_card_image
from jev_workspace.core.vision.quality import assess_image_quality
from jev_workspace.management import _apply_ocr_template_rules


def photo(blank=False):
    image = Image.new('RGB', (640, 480), '#bbbbbb')
    if not blank:
        draw = ImageDraw.Draw(image)
        draw.polygon([(80, 75), (560, 90), (535, 385), (95, 365)], fill='white', outline='black', width=5)
        draw.text((140, 180), 'DOCUMENT SAMPLE', fill='black')
    out = BytesIO()
    image.save(out, 'JPEG')
    return out.getvalue()


def template(admin):
    return next(x['id'] for x in admin.get('/v1/workspace/ocr/templates').json()['items'] if x['kind']=='identity')


CORNERS = json.dumps([[.125,.15625],[.875,.1875],[.8359375,.8020833],[.1484375,.7604167]])


def test_normalize_file_base64_and_binary_same_contract(admin):
    tid = template(admin)
    fields={'template_id':tid,'corners':CORNERS}
    first=admin.post('/v1/workspace/ocr/images/normalize',data=fields,files={'image':('test.jpg',photo(),'image/jpeg')})
    assert first.status_code==200, first.text
    value=first.json()['image']
    assert (value['width'],value['height'],value['dpi'])==(1011,638,300)
    assert value['method']=='manual_four_corners'
    second=admin.post('/v1/workspace/ocr/images/normalize',data={**fields,'image':base64.b64encode(photo()).decode()})
    assert second.status_code==200
    assert second.json()['image']['data_base64']==value['data_base64']
    binary=admin.post('/v1/workspace/ocr/images/normalize',data={**fields,'output_type':'binary'},files={'image':('test.jpg',photo(),'image/jpeg')})
    assert binary.status_code==200 and binary.headers['content-type']=='image/jpeg'
    assert binary.content==base64.b64decode(value['data_base64'])
    image=Image.open(BytesIO(binary.content))
    assert image.size==(1011,638) and image.info['dpi']==(300,300)
    assert binary.headers['cache-control']=='no-store'


def test_auto_corners_and_print_mode(admin):
    tid=template(admin)
    result=admin.post('/v1/workspace/ocr/images/normalize',data={'template_id':tid,'print_mode':'true'},files={'image':('test.jpg',photo(),'image/jpeg')})
    assert result.status_code==200, result.text
    assert result.json()['image']['method']=='detected_four_corners'
    rgb=Image.open(BytesIO(base64.b64decode(result.json()['image']['data_base64'])))
    red,green,blue=rgb.split()
    assert red.tobytes()==green.tobytes()==blue.tobytes()


def test_missing_boundary_does_not_return_uncropped_photo(admin):
    result=admin.post('/v1/workspace/ocr/images/normalize',data={'template_id':template(admin)},files={'image':('blank.jpg',photo(True),'image/jpeg')})
    assert result.status_code==422 and 'card_boundary_not_found' in result.text


@pytest.mark.parametrize('corners', ['null','{}','[[0,0],[0,0],[0,0],[0,0]]','[[0,0],[1,0],[1,1],[2,1]]','[[0,0],[1,0],[1,1],[0,NaN]]','[[false,0],[1,0],[1,1],[0,1]]'])
def test_invalid_corners_are_rejected(admin,corners):
    result=admin.post('/v1/workspace/ocr/images/normalize',data={'template_id':template(admin),'corners':corners},files={'image':('test.jpg',photo(),'image/jpeg')})
    assert result.status_code==422


@pytest.mark.parametrize('image', ['https://example.com/photo.jpg','C:/secret.jpg','data:image/jpeg;base64,AAAA','not base64'])
def test_no_url_path_or_base64_guessing(admin,image):
    result=admin.post('/v1/workspace/ocr/images/normalize',data={'template_id':template(admin),'image':image})
    assert result.status_code==422


def test_admin_jwt_can_crop_and_manage_templates(client):
    token=client.post("/v1/auth/login", json={"username":"admin","password":"IsolatedWorkspacePassword!"}).json()['access_token']
    headers={'Authorization':'Bearer '+token}
    tid=next(x['id'] for x in client.get('/v1/workspace/ocr/templates',headers=headers).json()['items'] if x['kind']=='card')
    assert client.post('/v1/workspace/ocr/images/normalize',headers=headers,data={'template_id':tid,'corners':CORNERS},files={'image':('test.jpg',photo(),'image/jpeg')}).status_code==200
    assert client.post('/v1/workspace/ocr/template-parameters/reset',headers=headers,json={'template_id':tid}).status_code==200


def test_recognition_opt_in_image_preserves_fields_and_supports_base64(admin,monkeypatch):
    tid=template(admin)
    def recognize(content,**kwargs):
        return RecognitionResult(request_id='mock',status=RecognitionStatus.NEEDS_REVIEW,side=CardSide.UNKNOWN,fields={},image_quality=assess_image_quality(Image.open(BytesIO(content))))
    monkeypatch.setattr(admin.app.state.recognition_service,'recognize',recognize)
    fields={'template_id':tid,'image':base64.b64encode(photo()).decode()}
    plain=admin.post('/v1/workspace/ocr/recognitions',data=fields)
    assert plain.status_code==200 and 'normalized_image' not in plain.json()['processing']
    normalized=admin.post('/v1/workspace/ocr/recognitions',data={**fields,'return_image':'true','corners':CORNERS})
    assert normalized.status_code==200
    assert normalized.json()['fields']==plain.json()['fields']
    assert normalized.json()['processing']['normalized_image']['status']=='normalized'
    missing=admin.post('/v1/workspace/ocr/recognitions',data={**fields,'return_image':'true','image':base64.b64encode(photo(True)).decode()})
    assert missing.status_code==200 and missing.json()['processing']['normalized_image']['status']=='needs_corners'


def test_partial_card_and_bad_checksum_never_pass():
    for number in ['6211858000181','6217858000183478','6217858000183464197']:
        out=_apply_ocr_template_rules({'fields':{},'raw_ocr_lines':[{'text':number,'confidence':.99}], 'completion':{'complete':True,'eligible_for_nx':True}}, {'id':'test','kind':'card','rules':{}})
        assert out['fields']['card_number']['value']==number
        assert out['fields']['card_number']['valid'] is False
        assert out['status']=='needs_review'
        assert not out['completion']['eligible_for_nx']


def test_full_number_beats_high_confidence_truncated_prefix():
    out=_apply_ocr_template_rules({'fields':{},'raw_ocr_lines':[{'text':'6217858000183478','confidence':.99},{'text':'6217858000183478459','confidence':.94}]},{'id':'test','kind':'card','rules':{}})
    assert out['fields']['card_number']['value']=='6217858000183478459'
    assert out['fields']['card_number']['valid'] is True


def test_crop_only_never_invokes_ocr(admin,monkeypatch):
    def no_ocr(*args,**kwargs):
        raise AssertionError('normalization must not invoke OCR')
    monkeypatch.setattr(admin.app.state.recognition_service,'recognize',no_ocr)
    response=admin.post('/v1/workspace/ocr/images/normalize',data={'template_id':template(admin),'corners':CORNERS},files={'image':('test.jpg',photo(),'image/jpeg')})
    assert response.status_code==200


def test_auto_crop_prefers_card_ratio_over_larger_background_rectangle():
    image=Image.new('RGB',(640,850),'#dddddd')
    draw=ImageDraw.Draw(image)
    draw.rectangle((20,20,620,830),fill='#222222')
    draw.rounded_rectangle((100,100,520,770),radius=18,fill='white')
    _,metadata=normalize_card_image(image)
    xs=[point[0] for point in metadata['corners']]
    assert min(xs) > .12 and max(xs) < .86

