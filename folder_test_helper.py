"""Test helper: answer the 'Which folder?' prompt with the General folder."""


def pick_general(handle, db, calls, uid):
    if not calls or calls[-1][0] != 'sendMessage':
        return
    kw = calls[-1][1]
    if not kw.get('text', '').startswith('Which folder') or kw.get('chat_id') != uid:
        return
    folder = db.execute("SELECT id FROM folders WHERE user_id=? AND name='General'", (uid,)).fetchone()[0]
    handle({'callback_query': {'id': 'q', 'from': {'id': uid},
            'message': {'message_id': 1, 'chat': {'id': uid, 'type': 'private'}},
            'data': f'addfolder:{folder}'}})
