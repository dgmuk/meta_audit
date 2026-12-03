from bot.local_test import eligible

def message(user_id=42, username='Dgmukhin', text='/start', kind='private'):
    return {'chat':{'type':kind},'from':{'id':user_id,'username':username},'text':text}

def test_only_expected_private_start_can_pin_owner():
    assert eligible(message(),None)
    assert not eligible(message(username='stranger'),None)
    assert not eligible(message(text='hello'),None)
    assert not eligible(message(kind='group'),None)

def test_pinned_numeric_id_survives_username_change():
    assert eligible(message(username='new_username',text='/lesson'),42)
    assert not eligible(message(user_id=43),42)

def test_real_aiogram_update_keeps_wire_field_names():
    from aiogram.types import Update
    raw={'update_id':1,'message':{'message_id':1,'date':0,
         'chat':{'id':42,'type':'private'},
         'from':{'id':42,'is_bot':False,'first_name':'Тест','username':'Dgmukhin'},
         'text':'/start'}}
    data=Update.model_validate(raw).model_dump(exclude_none=True,by_alias=True)
    assert eligible(data['message'],None)
    assert data['message']['from']['id']==42

def test_real_callback_keeps_wire_field_names():
    from aiogram.types import Update
    raw={'update_id':2,'callback_query':{'id':'query','chat_instance':'test','data':'resume',
         'from':{'id':42,'is_bot':False,'first_name':'Тест'}}}
    data=Update.model_validate(raw).model_dump(exclude_none=True,by_alias=True)
    assert data['callback_query']['from']['id']==42
