from scrapli import Cli, AuthOptions, SessionOptions
from scrapli.transport import BinOptions
seen=[]
d=Cli("172.30.177.2", definition_file_or_name="mikrotik_routeros",
  auth_options=AuthOptions(username="admin+cte", password="admin"),
  transport_options=BinOptions(enable_strict_key=False, known_hosts_path="/dev/null"),
  session_options=SessionOptions(return_char="\r", operation_timeout_ns=8_000_000_000, recorder_callback=seen.append))
try:
    d.open()
except Exception as e:
    print("EXC", type(e).__name__, e)
print(repr("".join(seen)[-300:]))
try:
    print("READ", d.read(4096) if d.ptr is not None else None)
except Exception as e: print("readexc", e)
