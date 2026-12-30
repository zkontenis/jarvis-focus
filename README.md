# JARVIS FOCUS V2
A read-only personal developer agent on Fly.io Sprites 2. It automatically discovers open public GitHub issues tagged bounty or reward, evaluates skill fit, scope, assignment, sponsor association and discussion volume, then shows a prioritized queue. Reward claims are not equivalent to verified funding. No AI-model inference or automated submissions are included; V2 uses transparent heuristics.

## Run
Python 3.10+. No external Python dependencies.
```sh
python3 -m unittest -v
python3 app.py scan --demo
python3 app.py serve
```
Open http://127.0.0.1:8080. The synthetic demo is clearly labelled. For a recorded live scan, open the [public interactive demo](https://zkontenis.github.io/jarvis-focus/) or demo_snapshot.html. The demo displays a snapshot of a real Sprite connector scan, not a live API endpoint.

## Fly.io
Create a Sprites 2 sandbox, set your budget, and create a Custom API connector named github-readonly with base API URL https://api.github.com. Use a narrowly scoped GitHub fine-grained token for public read access, with an expiration date; never put it in source. Restrict connector access to the sandbox. Copy the source there, then run:
```sh
sprite-env connectors find github-readonly
python3 app.py scan --discover --limit 12
python3 app.py serve --host 0.0.0.0 --port 8080
```
The discovery mode performs fixed public-only searches and checks repo visibility before ranking. You may use --repo owner/repo for a targeted scan. Keep the service private unless you intentionally publish it. Local state is SQLite. Paid services, payments, GitHub mutations and third-party account access are not performed by this agent.

## Limitations
Only a bounded sample, not all GitHub. Sponsor association and reward mentions are not proof of funds, eligibility, or payment. Check official terms and competing claims before acting. No recurring scan is configured. No income or contest win claimed.
