"""Current native literal-search projection readback, selected F14 synthetic corpus only."""
FORMAT = 'unicode17-ecmascript-literal-v1'
MARKERS = {
    'sqlite': 'cfbd2ce2aa31428ab43e55f7820a6acedeabf2fe5f1a0a258a73adf63b35a7de',
    'postgres': '448818bbd5c6ff77fbd24fc64f0065d96eb6366dedabea9e4b651cea4e02b208',
}

def read_literal_projection(query, workspace, sym, backend):
    # The observer's existing read-only snapshot includes actual committed SQL
    # rows and migration markers; never derive the projection from message text.
    marker = list(query('SELECT driver,checksum FROM schema_migrations WHERE version=8'))
    assert marker == [(backend, MARKERS[backend])], 'unexpected literal-search migration marker'
    counts = dict(query('SELECT message_id,COUNT(*) FROM search_mentions WHERE workspace_id=? GROUP BY message_id', (workspace,)))
    rows = []
    for mid, channel, text, updated in query(
        'SELECT message_id,channel_id,text_lower,updated_ms FROM search_documents WHERE workspace_id=? ORDER BY message_id',
        (workspace,),
    ):
        # No raw non-synthetic or mention text exported. The selected corpus
        # only has printable ASCII, tabs/newlines and one middle dot.
        assert type(text) is str and len(text) <= 4096 and all(
            32 <= ord(ch) <= 126 and ch != '@' or ch in '\t\n·' for ch in text
        ), 'unsupported synthetic literal projection text'
        rows.append({
            'message': sym('message', mid), 'channel': sym('channel', channel),
            'projectionFormat': FORMAT, 'textLower': text, 'updatedMs': updated,
            'mentionCount': counts.pop(mid, 0),
        })
    assert not counts, 'orphan search mention projection'
    return rows
