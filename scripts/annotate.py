"""For GitHub Actions: put the end of a log on the check itself, so a failure can be read without the full log."""
import sys

text = open(sys.argv[1], encoding="utf-8", errors="replace").read()[-6000:]
print("::notice title=log::" + text.replace("%", "%25").replace("\r", "").replace("\n", "%0A").encode("ascii", "replace").decode())
