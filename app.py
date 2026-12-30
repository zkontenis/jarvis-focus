"""JARVIS Focus — read-only personal developer opportunity agent."""
import argparse, datetime as dt, json, os, re, sqlite3, subprocess, urllib.request, urllib.parse
from pathlib import Path
from contextlib import closing
from decimal import Decimal
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
ROOT=Path(__file__).resolve().parent
DB=Path(os.environ.get("JARVIS_DB", str(ROOT/"state.sqlite3")))
REPO=re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
REWARD=re.compile(r"(?:USD\s*|US\$\s*|\$\s*)([0-9][0-9,]*(?:\.\d{1,2})?)",re.I)
def utc(): return dt.datetime.now(dt.timezone.utc).isoformat()
def db():
    c=sqlite3.connect(DB)
    c.execute("create table if not exists scans(id integer primary key, created text, mode text, payload text)")
    return c
def save(payload, mode):
    with closing(db()) as c, c: c.execute("insert into scans(created,mode,payload) values(?,?,?)",(utc(),mode,json.dumps(payload)))
def last():
    with closing(db()) as c:
        row=c.execute("select created,mode,payload from scans order by id desc limit 1").fetchone()
    return {"created":row[0],"mode":row[1],"items":json.loads(row[2])} if row else {"mode":"not run","items":[]}
def connector():
    r=subprocess.run(["sprite-env","connectors","find","github-readonly"],capture_output=True,text=True,check=True,timeout=15)
    v=json.loads(r.stdout)
    if v.get("match")!="connected": raise RuntimeError("GitHub connector is not connected")
    c=v["connector"]
    if urllib.parse.urlsplit(c.get("base_api_url","")).hostname != "api.github.com": raise RuntimeError("Unexpected connector upstream")
    url=c["gateway_base_url"].rstrip("/")
    p=urllib.parse.urlsplit(url)
    if p.scheme not in ("http","https") or not p.hostname: raise RuntimeError("Unexpected gateway URL")
    return url
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
def get_json(base,path):
    req=urllib.request.Request(base+path,headers={"Accept":"application/vnd.github+json","User-Agent":"JARVIS-Focus"})
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=20) as r:
        raw=r.read(4_000_001)
    if len(raw)>4_000_000: raise RuntimeError("Response too large")
    return json.loads(raw)
def public_repo(base,repo):
    if not REPO.fullmatch(repo): return False
    info=get_json(base,"/repos/"+repo)
    return isinstance(info,dict) and info.get("private") is False and info.get("visibility","public")=="public" and not info.get("archived",False)
def search_repo(issue):
    u=urllib.parse.urlsplit(str(issue.get("repository_url","")))
    repo=u.path.removeprefix("/repos/")
    return repo if u.scheme=="https" and u.hostname=="api.github.com" and u.path.startswith("/repos/") and REPO.fullmatch(repo) else None
def discover(base,skills,limit=20):
    # Fixed public-only queries, bounded reads. No request uses user-supplied URLs.
    since=(dt.datetime.now(dt.timezone.utc)-dt.timedelta(days=90)).date().isoformat()
    queries=["label:bounty","label:reward"]
    out=[]; seen=set(); checked={}
    for qualifier in queries:
        q="is:issue is:open is:public no:assignee "+qualifier+" updated:>="+since
        data=get_json(base,"/search/issues?"+urllib.parse.urlencode({"q":q,"sort":"updated","order":"desc","per_page":min(limit,20)}))
        if not isinstance(data,dict) or not isinstance(data.get("items"),list): raise RuntimeError("Unexpected search response")
        for issue in data["items"]:
            if len(out)>=limit: return out
            repo=search_repo(issue)
            if not repo or issue.get("state")!="open" or issue.get("assignees") or "pull_request" in issue: continue
            key=(repo,issue.get("number"))
            if key in seen: continue
            seen.add(key)
            if repo not in checked: checked[repo]=public_repo(base,repo)
            if not checked[repo]: continue
            item=assess(repo,issue,skills)
            if item["funding"]!="UNVERIFIED": continue
            item["discovery"]="public search"
            out.append(item)
    return out
def fetch(base,repo):
    if not REPO.fullmatch(repo): raise ValueError("Expected owner/repo")
    # Confirm public visibility before retrieving issue contents.
    meta=urllib.request.Request(base+"/repos/"+repo,headers={"Accept":"application/vnd.github+json","User-Agent":"JARVIS-Focus"})
    with urllib.request.build_opener(NoRedirect()).open(meta,timeout=20) as r:
        info=json.loads(r.read(1_000_000))
    if not isinstance(info,dict) or info.get("private") is not False or info.get("visibility","public")!="public":
        raise RuntimeError("Only public repositories are allowed")
    url=base+"/repos/"+repo+"/issues?state=open&per_page=40&sort=updated"
    request=urllib.request.Request(url,headers={"Accept":"application/vnd.github+json","User-Agent":"JARVIS-Focus"})
    with urllib.request.build_opener(NoRedirect()).open(request,timeout=20) as r:
        raw=r.read(4_000_001)
        if len(raw)>4_000_000: raise RuntimeError("Response too large")
        data=json.loads(raw)
    if not isinstance(data,list): raise RuntimeError("Unexpected GitHub response")
    return [x for x in data if isinstance(x,dict) and "pull_request" not in x and x.get("state")=="open"]
def reward_amount(title,body):
    # A dollar sign in an unrelated body paragraph is not evidence of a reward.
    if re.search(r"\bbounty\s*:?\s*\d+(?:[-–]\d+)?\s+RTC\b",title,re.I) or re.search(r"\bRTC\b",title,re.I):
        return None
    pattern=r"(?:USD\s*|US\$\s*|\$\s*)([0-9][0-9,]*(?:\.\d{1,2})?)\s*([kK])?(?![\w.])"
    match=re.search(pattern,title,re.I)
    if not match:
        match=re.search(r"(?:bounty|reward|payout)\s*[:=–-]?\s*"+pattern,body,re.I)
    if not match: return None
    amount=Decimal(match.group(1).replace(",",""))*(1000 if match.group(2) else 1)
    if amount<=0 or amount>1000000: return None
    return format(amount.normalize(),"f")
def assess(repo, issue, skills):
    title=str(issue.get("title",""))[:240]; body=str(issue.get("body") or "")[:12000]
    labels=[str(x.get("name",""))[:60] for x in issue.get("labels",[]) if isinstance(x,dict)]
    text=(title+" "+" ".join(labels)+" "+body).lower()
    matches=[s for s in skills if s.lower() in text]
    amount=reward_amount(title,body)
    association=issue.get("author_association","UNKNOWN")
    sponsor_signal=association in ("OWNER","MEMBER","COLLABORATOR") and bool(amount)
    comments=max(0,int(issue.get("comments") or 0))
    assigned=bool(issue.get("assignees") or issue.get("assignee"))
    ready=any(x in text for x in ("acceptance criteria","steps to reproduce","expected behavior","test case"))
    claim=bool(re.search(r"\bbounty\b|\breward\b|\bpaid\b",text))
    score=max(0,min(100,25+min(30,len(matches)*10)+(20 if ready else 0)+(15 if claim else 0)+(10 if sponsor_signal else 0)-min(15,comments//3)-(35 if assigned else 0)))
    if not assigned and ready: recommendation="Review acceptance criteria; reproduce locally; estimate effort."
    elif assigned: recommendation="Skip unless maintainer confirms collaboration."
    else: recommendation="Clarify scope before investing time."
    if amount or claim: recommendation+=" Verify sponsor funding, competing claims, AI eligibility and payment terms before work."
    if comments>=25: recommendation+=" High discussion volume; check whether work is already underway."
    number=int(issue["number"])
    return {"repo":repo,"number":number,"title":title,"url":"https://github.com/"+repo+"/issues/"+str(number),
      "score":score,"skills":matches,"labels":labels,"assigned":assigned,"scope_clear":ready,
      "reward_mention":amount,"funding":"UNVERIFIED" if amount or claim else "NONE STATED",
      "recommendation":recommendation,"sponsor_signal":sponsor_signal,"author_association":association,"comments":comments,"updated_at":issue.get("updated_at"),"payment_verified":False}
def scan(repos,skills,mode,discovery=False,limit=20):
    items=[]
    if mode=="demo":
        data=json.loads((ROOT/"demo_issues.json").read_text())
        for x in data: items.append(assess(x["repo"],x,skills))
    else:
        base=connector()
        if discovery: items.extend(discover(base,skills,limit))
        for repo in repos:
            for x in fetch(base,repo): items.append(assess(repo,x,skills))
    items=list({(x["repo"],x["number"]):x for x in items}.values())
    items.sort(key=lambda x:(-x["score"],x["repo"],x["number"]))
    save(items,mode)
    return items
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path=urllib.parse.urlsplit(self.path).path
        if path=="/": b=(ROOT/"index.html").read_bytes(); typ="text/html; charset=utf-8"
        elif path=="/api/report": b=json.dumps(last()).encode(); typ="application/json"
        elif path=="/health": b=b'{"ok":true}'; typ="application/json"
        else: self.send_error(404); return
        self.send_response(200); self.send_header("Content-Type",typ); self.send_header("Content-Length",str(len(b)))
        self.send_header("Cache-Control","no-store"); self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers(); self.wfile.write(b)
    def do_POST(self): self.send_error(405)
def main():
    p=argparse.ArgumentParser(); sub=p.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("scan"); a.add_argument("--demo",action="store_true"); a.add_argument("--repo",action="append",default=[]); a.add_argument("--skills",default="python,javascript,api,testing"); a.add_argument("--discover",action="store_true"); a.add_argument("--limit",type=int,choices=range(1,21),default=12)
    s=sub.add_parser("serve"); s.add_argument("--host",default="127.0.0.1"); s.add_argument("--port",type=int,default=8080)
    args=p.parse_args()
    if args.cmd=="scan":
        if not args.demo and not args.repo and not args.discover: p.error("Supply a public --repo owner/repo or --discover.")
        result=scan(args.repo,[x.strip() for x in args.skills.split(",") if x.strip()],"demo" if args.demo else "live-connector",args.discover,args.limit)
        print(json.dumps({"count":len(result),"mode":"demo" if args.demo else "live-connector"},indent=2))
    else: ThreadingHTTPServer((args.host,args.port),Handler).serve_forever()
if __name__=="__main__": main()
