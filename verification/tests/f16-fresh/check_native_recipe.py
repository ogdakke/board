"""Pure source mutation shape controls. Never evidence of native execution."""
import importlib.util
import pathlib
p=pathlib.Path(__file__).resolve().parents[2]/"Challenge/Fresh/native_mutant.py"
s=importlib.util.spec_from_file_location("challenge",p)
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
src=(m.ROOT/m.SOURCE).read_text()
new=m.mutate(src)
assert len(new)==len(src)+1
assert new.replace(m.NEW,m.OLD,1)==src
delta=m.make_patch(src).splitlines()[2:]
assert sum(x.startswith("-") for x in delta)==1 and sum(x.startswith("+") for x in delta)==1
for bad in (new,src.replace(m.OLD,m.NEW)):
    try:m.mutate(bad)
    except ValueError:pass
    else:raise AssertionError("altered preimage")
print("2 invalid preimages rejected; one exact comparator patch verified (NO NATIVE EXECUTION)")
