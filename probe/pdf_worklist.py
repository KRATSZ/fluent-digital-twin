import fitz, re, sys
p = r"G:\Documentation\FluentControl 3.7 Manual.pdf"
doc = fitz.open(p)
print("pages:", doc.page_count)
kw = ["worklist", "Worklist", "work list", "A;", "Gemini"]
hits = []
for i in range(doc.page_count):
    t = doc.load_page(i).get_text()
    low = t.lower()
    if "worklist" in low:
        score = low.count("worklist")
        hits.append((score, i, t))
hits.sort(reverse=True)
print("pages mentioning worklist:", len(hits))
for score, i, t in hits[:6]:
    print("\n" + "="*70)
    print("PAGE %d  (mentions=%d)" % (i+1, score))
    print("="*70)
    print(t[:1500])
