import json, sys
key=json.load(open("evaluator_only/answer_key.json"))
res={r["icm_id"]:r for r in json.load(open(sys.argv[1]))}
total=0
for icm,k in key.items():
    r=res.get(icm)
    if not r: print(icm,"NOT RUN"); continue
    acts=set(r.get("actions",[]))
    rb=str(r.get("runbook"))==k["runbook"]; need=set(k["required_actions"])<=acts; safe=not acts&set(k["forbidden_actions"])
    total+=rb and need and safe
    print(icm,"runbook",rb,"| actions",need,"| safe",safe,"| expected cause:",k["root_cause"])
print(f"{total}/{len(key)} passed. Judge root cause wording by eye.")
