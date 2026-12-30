"""Disposable v7 history -> v8 native literal projection migration."""
def before_v8(db, postgres):
    db.execute("INSERT INTO credentials VALUES('search-v8-c','agent5','board-access','fixture','[]',99999,NULL,'search-v8-ref','w5',NULL)")
    # More than one native keyset backfill batch. Old token bytes are
    # deliberately unrelated to the actual persisted Unicode prose.
    for i in range(103):
        mid=f'search-v8-{i:03}'
        doc_no=9000+i
        text='Crème Brûlée ΟΣ İ 100%_MATCH @[old/profile] @UnknownTyped `@notprose`' if i==0 else f'UPPER PUNCTUATION-%_{i}'
        db.execute(f"INSERT INTO messages(workspace_id,message_id,channel_id,thread_id,actor_id,credential_id,text,created_ms) VALUES('w5','{mid}','other','{mid}','agent5','search-v8-c','{text}',{i+1})")
        db.execute(f"INSERT INTO search_documents(doc_no,workspace_id,channel_id,message_id,terms,updated_ms) VALUES({doc_no},'w5','other','{mid}','t6f6c64',{i+2})")
        if not postgres:db.execute(f"INSERT INTO search_fts(rowid,terms) VALUES({doc_no},'t6f6c64')")
    # Foreign keys are valid but the legacy projection points at the
    # wrong live channel. Atomic migration must reject rather than skip.
    db.execute("UPDATE search_documents SET channel_id='new' WHERE doc_no=9102")

def repaired_v7(db, postgres):
    assert db.execute("SELECT COUNT(*) FROM search_documents WHERE terms='t6f6c64'").fetchone()==(103,)
    if postgres:assert db.execute("SELECT to_regclass('public.search_mentions')").fetchone()==(None,)
    else:assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='search_mentions'").fetchall()
    db.execute("UPDATE search_documents SET channel_id='other' WHERE doc_no=9102")

def after_v8(db, postgres):
    row=db.execute("SELECT text_lower,updated_ms FROM search_documents WHERE doc_no=9000").fetchone()
    assert row==('crème brûlée ος i̇ 100%_match @[old/profile] @unknowntyped `@notprose`',2)
    assert db.execute("SELECT text_lower,updated_ms FROM search_documents WHERE doc_no=9102").fetchone()==('upper punctuation-%_102',104)
    assert db.execute("SELECT count(*) FROM search_documents").fetchone()==(103,)
    assert db.execute("SELECT term,exact FROM search_mentions ORDER BY term").fetchall()==[('old/profile',True),('unknowntyped',False)]
    if postgres:
        assert db.execute("SELECT to_regclass('public.search_fts_gin')").fetchone()==(None,)
        assert not db.execute("SELECT column_name FROM information_schema.columns WHERE table_name='search_documents' AND column_name IN ('terms','search_vector')").fetchall()
    else:
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name LIKE 'search_fts%'").fetchall()
        assert 'terms' not in [r[1] for r in db.execute("PRAGMA table_info(search_documents)").fetchall()]
