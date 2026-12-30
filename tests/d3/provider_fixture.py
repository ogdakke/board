"""Synthetic issuer/subject identities only; exercised on both migration engines."""

def before_v4(db, integrity_error):
    db.execute("INSERT INTO users VALUES('oidc-a',TRUE,'A'),('oidc-b',TRUE,'B')")
    db.execute("INSERT INTO external_identities VALUES('https://google.example.test','same-sub','oidc-a','google')")
    rejected(db, integrity_error, "('https://id.example.test','same-sub','oidc-b','corporate')")


def rejected(db, integrity_error, values):
    try:
        db.execute('INSERT INTO external_identities VALUES' + values)
    except integrity_error:
        return
    raise AssertionError('unexpectedly stored invalid synthetic identity')


def after_v4(db, integrity_error):
    assert db.execute("SELECT issuer,subject,user_id,provider FROM external_identities ORDER BY issuer").fetchall() == [
        ('https://google.example.test', 'same-sub', 'oidc-a', 'google')]
    db.execute("INSERT INTO external_identities VALUES('https://id.example.test','same-sub','oidc-b','corporate')")
    assert db.execute("SELECT user_id,provider FROM external_identities WHERE subject='same-sub' ORDER BY issuer").fetchall() == [
        ('oidc-a', 'google'), ('oidc-b', 'corporate')]
    rejected(db, integrity_error, "('https://google.example.test','same-sub','oidc-b','corporate')")
    rejected(db, integrity_error, "('https://id.example.test','foreign','missing','corporate')")
    for provider in ('', 'a' * 41):
        rejected(db, integrity_error, f"('https://id.example.test','other','oidc-b','{provider}')")
