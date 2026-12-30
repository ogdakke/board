"""Independent selected-trace oracle; historical token traces remain replayable.

This is not a general Unicode17 normalization or mention parser proof. Native
normalization is tested separately against the Unicode17 ECMAScript oracle.
For the selected no-mention corpus, literal lowercase is independently exact.
"""
FORMAT = 'unicode17-ecmascript-literal-v1'
MARKERS = {
    'sqlite': 'cfbd2ce2aa31428ab43e55f7820a6acedeabf2fe5f1a0a258a73adf63b35a7de',
    'postgres': '448818bbd5c6ff77fbd24fc64f0065d96eb6366dedabea9e4b651cea4e02b208',
}
V8_FIELDS = frozenset({'message', 'channel', 'projectionFormat', 'textLower', 'updatedMs', 'mentionCount'})

def literal_variant(migrations, backend):
    # Caller validates the common trace migration observation grammar first.
    # A newer schema must carry the exact immutable v8 marker, never guess
    # format from the data itself or accept a stale row under a new marker.
    if not any(row[0] >= 8 for row in migrations):
        return False
    markers = [row for row in migrations if row[0] == 8]
    if markers != [[8, backend, MARKERS[backend]]]:
        raise ValueError('invalid literal-search migration marker')
    return True

def selected_literal_fold(text):
    if type(text) is not str or len(text) > 4096:
        raise ValueError('unsupported selected projection text')
    out = []
    for ch in text:
        if ch in '\t\n·':
            out.append(ch)
        elif ' ' <= ch <= '~' and ch != '@':
            out.append(chr(ord(ch) + 32) if 'A' <= ch <= 'Z' else ch)
        else:
            raise ValueError('unsupported selected projection text')
    return ''.join(out)

def literal_row_matches(row, text):
    return (
        type(row) is dict and set(row) == V8_FIELDS
        and row['projectionFormat'] == FORMAT
        and type(row['mentionCount']) is int and row['mentionCount'] == 0
        and row['textLower'] == selected_literal_fold(text)
    )
