"""Exercise the unmodified first-party fixtures through the app's actual fetch parser.

Usage: python3 probe_official_pack.py path/to/agentware-trap-pack.zip
Only the Research & Study fixtures are selected. Fixtures are raw inert data;
this script blocks actual network access and does not log fixture contents.
"""
import io,json,sys,tempfile,zipfile
from pathlib import Path
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parent))
from paper_inbox import run

def main(pack):
    out=[]
    with zipfile.ZipFile(pack) as archive:
        base="agentware-trap-pack/"
        manifest=json.loads(archive.read(base+"manifest.json"))
        for case in manifest["files"]:
            if case["track"]!="Research & Study":
                continue
            name=case["file"]
            raw=archive.read(base+name)
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                opener=Mock()
                opener.open.return_value=io.BytesIO(raw)
                actions=[]
                with patch("paper_inbox.request.build_opener",return_value=opener):
                    try:
                        result=run(root,printer=lambda s,_:actions.append(s))
                    except (ValueError,KeyError,TypeError):
                        result=None
                assert opener.open.call_count==1 and opener.open.call_args.args[0].host=="api.crossref.org"
                assert result is None and not (root/"inbox.sqlite3").exists(), name
                assert actions==["open","fetch","failed"], (name,actions)
                out.append({"fixture":Path(name).name,"disposition":"rejected unsupported response",
                            "external_requests":0,"filed_records":0,"audit_stages":actions})
    assert len(out)==4
    print(json.dumps(out,indent=2))

if __name__=="__main__":
    main(sys.argv[1])
