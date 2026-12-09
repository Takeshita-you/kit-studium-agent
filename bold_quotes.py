import pathlib,sys
p=pathlib.Path(sys.argv[1]);s=p.read_text(encoding="utf-8")
out=[];depth=0;i=0
# wrap top-level „…“ in ** ** unless already bold
res=[];start=None
for idx,ch in enumerate(s):
    if ch=="„":
        if depth==0: start=len(res)
        depth+=1
        res.append(ch)
    elif ch=="“" and depth:
        depth-=1; res.append(ch)
        if depth==0:
            before="".join(res[max(0,start-2):start])
            if before!="**":
                res.insert(start,"**"); res.append("**")
    else:
        res.append(ch)
t="".join(res)
# don't bold inside code blocks / tables? keep tables bold too; remove bold inside ``` blocks
parts=t.split("```")
for k in range(1,len(parts),2): parts[k]=parts[k].replace("**„","„").replace("“**","“")
t="```".join(parts)
p.write_text(t,encoding="utf-8");print("bolded",t.count("**„"))
