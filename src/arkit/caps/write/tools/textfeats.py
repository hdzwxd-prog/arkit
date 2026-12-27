"""Text features of a paper (used by gap.py). parse() splits extracted PDF text into sections, feats() measures.

The features that gap.py compares (its NAME table) are measured exactly as the domain pack measured the real papers:
a change to one of them here changes the measurement on one side only and makes the bands meaningless.
numpy is imported when parse() or feats() is first called, so that importing this file never fails without it."""
import json,re,unicodedata,collections
from pathlib import Path
np=None
def _numpy():
    global np
    if np is None:
        try: import numpy
        except ImportError: raise ImportError('the text features need numpy (pip install "arkit[write]", or pip install numpy)') from None
        np=numpy
    return np
AB=r'(?:Fig|Figs|Eq|Eqs|Ref|Refs|Sec|Secs|Tab|Prop|Thm|Def|al|vs|i\.e|e\.g|cf|etc|Dr|approx|resp|No|no|Vol|pp|St|[A-Z])\.$'
W=re.compile(r"[A-Za-z]{2,}(?:['’][a-z]+)?|\b[aI]\b")
HEAD=re.compile(r'^\s*(?:(?:[IVX]+|\d{1,2})\.?\s+)?([A-Z][A-Za-z ,\-–:/&]{3,80})$')
NUM=re.compile(r'(?<![A-Za-z_\d.])\d+(?:[,;]\d{3})*(?:\.\d+)?(?![A-Za-z_\d])')
def load(p):
    t=open(p,encoding='utf8',errors='replace').read()
    t=unicodedata.normalize('NFKC',t).replace('\u00ad','').replace('\u2010','-').replace('\u2011','-')
    t=re.sub(r'(?<![\d:])(\d{1,3}):(\d+)(?![\d:])',lambda m:m.group(1)+'.'+m.group(2) if m.group(1)=='0' else m.group(0),t)
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]','',t).replace('\f','\n')
VOC=set()   # words of the real papers, used to mend ligatures lost in PDF text; empty = nothing is mended
def use_vocab(v):
    """The words of the real papers: a list, or the file that holds one (<corpus>/vocab.json); a missing file = none."""
    global VOC
    if isinstance(v,(list,tuple,set,frozenset)): VOC=set(v); return
    try: VOC=set(json.loads(Path(v).read_text(encoding='utf-8')))
    except (OSError,ValueError,TypeError): VOC=set()
def fixlig(t):
    def f(m):
        w=m.group(0); l=w.lower()
        if l in VOC: return w
        for i in range(len(w)+1):
            for g in ('ffi','ffl','fi','ff','fl'):
                if (l[:i]+g+l[i:]) in VOC: return w[:i]+g+w[i:]
        return w
    return re.sub(r'[A-Za-z]{4,}',f,t)
def kind(title):
    s=title.lower()
    if re.search(r'conclu|summary|closing',s): return 'concl'
    if 'introduction' in s: return 'intro'
    if re.search(r'main results?|^performance (index|measure)|problem',s): return 'method'
    if re.search(r'appendi|acknowledg|declaration|credit|data avail|funding|competing',s): return 'other'
    if re.search(r'result|simulat|numerical|experiment|case stud|performance|validation|evaluation|comparison|example|monte|discussion',s): return 'results'
    return 'method'
def parse(t):
    _numpy()
    raw=[l.strip() for l in t.split('\n')]
    # cut references
    idx=[i for i,l in enumerate(raw) if re.fullmatch(r'(?i)\s*(?:[IVX\d]+\.\s*)?references?\s*',l) and i>0.4*len(raw)]
    refs=raw[idx[-1]:] if idx else []
    L=raw[:idx[-1]] if idx else raw
    cnt=collections.Counter(re.sub(r'\d+','#',l) for l in L if len(l)>12)
    drop=lambda l:(not l or l.startswith('===== PAGE') or re.fullmatch(r'[\d\s]+',l) and len(l)<5 or 'ownloaded' in l or
       (cnt[re.sub(r'\d+','#',l)]>=3 and not re.match(r'(where|and|with)\b',l)) or re.search(r'AUTHOR ET AL|AUTHOR PREPRINT|Author preprint|IEEE TRANSACTIONS|doi\.org|TODO\(author|Contents lists available|All rights reserved|Authorized licensed|Restrictions apply',l))
    L=[l for l in L if not drop(l)]
    wc=[len(W.findall(l)) for l in L]
    bw=np.median([len(l) for l,c in zip(L,wc) if c>=6]) if any(c>=6 for c in wc) else 60
    prose=[False]*len(L); sec=['front']*len(L); cur='front'; caps=[]; incap=0; heads=[]
    neq=0; eqat=set(); runin=0; i=0
    FW=re.compile(r'\b(the|of|and|is|are|to|in|for|by|with|that|as|on|from|at|be|was|were|which|this|an|or|it|not|than|its|we|can|has|have|all|each)\b')
    ROM=dict(zip('I II III IV V VI VII VIII IX X XI XII'.split(),range(1,13))); secno=0; brk=set()
    while i<len(L):
        l=L[i]; sec[i]=cur
        prevp=i>0 and prose[i-1]; unfinished=prevp and not re.search(r'[.:?!]$|\.\s*\[[\d,–\- ]+\]$',L[i-1])
        # heading
        cand=None
        if re.fullmatch(r'(?:[IVX]+|\d{1,2})\.',l) and i+1<len(L) and re.match(r'[A-Z]',L[i+1]) and len(L[i+1])<80: cand=L[i+1]
        else:
            m=re.match(r'^(?:([IVX]+|\d{1,2})\.?\s+)([A-Z][A-Za-z ,\-–:/&()]{3,90})$',l)
            if m and not l.endswith('.') and wc[i]<=12:
                g=m.group(1); num=int(g) if g.isdigit() else ROM.get(g,0)
                if not unfinished or (num==secno+1 and (cur!='front' or 'ntroduction' in m.group(2).lower())): cand=m.group(2); secno=num
            elif re.fullmatch(r'(?i)(introduction|conclusions?|concluding remarks|appendix.{0,40}|acknowledge?ments?|summary|nomenclature|abstract|numerical (results|examples?|simulations?)|simulation results)',l): cand=l
        if cand and re.match(r'(?i)nomenclature',cand) and cur=='front': cur='nomen'; i+=1; continue
        if cand and not re.match(r'(?i)nomenclature|abstract',cand):
            k=kind(cand)
            if not(cur in('front','nomen') and k!='intro' and not re.match(r'^(I|1)\.',l)):
                cur=k; heads.append((k,cand)); sec[i]=cur; i+=1; continue
        if re.fullmatch(r'[A-K]\.|\d{1,2}\.\d{1,2}\.?(?:\d\.?)?',l) and i+1<len(L) and re.match(r'[A-Z]',L[i+1]) and len(L[i+1])<80 and cur!='front':
            brk.add(i); sec[i]=sec[i+1]=cur; i+=2; continue
        if cur!='front' and re.match(r'^(?:[A-K]\.|\d{1,2}\.\d{1,2}\.?(?:\d\.?)?)\s+[A-Z][^.=]{3,85}$',l) and wc[i]<=13 and not unfinished:
            brk.add(i); i+=1; continue
        m=re.match(r'(?i)^(fig\.|figure|table)\s*(\d+|[IVX]+)\b[.:]?\s*(.*)$',l)
        if m and not unfinished and (not m.group(3) or re.match(r'[A-Z(“]',m.group(3))) and not re.match(r'^(Fig|Table).{0,14}\b(shows?|gives?|lists?|presents?|and)\b',l):
            txt=[m.group(3)]; j=i
            while (not re.search(r'\.$',L[j])) and j-i<6 and j+1<len(L):
                n=L[j+1]
                if (wc[j+1]<3 and txt[-1]) or re.match(r'(?i)^(fig\.|figure|table)\s*\d',n): break
                if txt[-1] and re.match(r'^[A-Z]',n) and len(L[j])<0.6*bw: break
                j+=1; txt.append(n)
            caps.append((m.group(1).lower()[:3],m.group(2),' '.join(txt)))
            for q in range(i,j+1): sec[q]=cur
            i=j+1; continue
        if re.fullmatch(r'.{0,60}\(\s*\d{1,3}[a-z]?\s*\)',l) and wc[i]<4: neq+=1; eqat.add(i)
        letters=sum(c.isalpha() for c in l)/max(1,len(l))
        nf=len(FW.findall(l))
        ok=(wc[i]>=5 and letters>.55 and nf>=1) or (wc[i]>=4 and nf>=2) or (len(l)>.75*bw and wc[i]>=4 and letters>.55)
        if re.match(r'^[^=]{1,40}=\s*[a-z]',l) and cur=='front': ok=False
        if not ok and unfinished and wc[i]>=1 and re.search(r'\.$',l) and len(l)<.75*bw: ok=True
        prose[i]=ok; i+=1
    # assemble units: (sec, text, parabreak)
    toks=[]; paras=[]; curp=[]; cs=None; last=None
    def flush():
        nonlocal curp
        if curp: paras.append((cs,' '.join(curp)))
        curp=[]
    for i,l in enumerate(L):
        if not prose[i]: continue
        gap=last is not None and i-last>1
        haseq=gap and any(q in eqat for q in range(last,i))
        if cs!=sec[i] or (gap and any(q in brk for q in range(last,i))): flush(); cs=sec[i]
        elif gap:
            if haseq:
                curp.append('<EQ>')
                if re.match(r'^[A-Z]',l) and False: flush()
            elif curp and re.search(r'[.?!]$',L[last]) and len(L[last])<.85*bw: flush()
            elif curp and re.match(r'^[A-Z]',l) and re.search(r'[.?!]$',L[last]) and False: flush()
        elif curp and re.search(r'[.?!]$|\.\s?\[[\d,–\- ]+\]$',L[last]) and len(L[last])<.85*bw and re.match(r'^[A-Z\d(]',l): flush()
        x=l
        if curp and re.search(r'[a-z]-$',curp[-1]) and re.match('[a-z]',x):
            h=curp[-1]; a=re.search(r'([A-Za-z]+)-$',h).group(1); b=re.match(r'[a-z]+',x).group(0)
            if (a+b).lower() in (VOC or {}): curp[-1]=h[:-1]+x
            else: curp[-1]=h+x
        else: curp.append(x)
        last=i
    flush()
    # section fallback
    return dict(paras=paras,caps=caps,neq=neq,heads=heads,refs=refs,bw=bw)
def sents(p):
    out=[];cur=[]
    T=p.split()
    for i,w in enumerate(T):
        cur.append(w)
        if re.search(r'[.?!][)\]”"]?$',w) and not re.search(AB,w.strip('()[]')) :
            if i+1==len(T) or re.match(r'^[A-Z“(\[\d<]',T[i+1]): out.append(' '.join(cur)); cur=[]
    if cur: out.append(' '.join(cur))
    return [s for s in out if len(W.findall(s))>=3]
CITE=re.compile(r'\[\s*\d{1,3}(?:\s*[,–\-;]\s*\d{1,3})*\s*\]')
REFNUM=re.compile(r'(?:Figs?\.?|Figures?|Tables?|Eqs?\.?|Equations?|Refs?\.?|Secs?\.?|Sections?|Steps?|Cases?|Scenarios?|Theorem|Lemma|Proposition|Remark|Assumption|Definition|Corollary|Algorithm|Problem|Phase|Instance)s?\s*\(?[\dIVX]+[a-z]?\)?(?:\s*(?:,|and|to|–|-)\s*\(?\d+[a-z]?\)?)*')
def nums(t): return NUM.findall(REFNUM.sub(' ',CITE.sub(' ',t)))
# Letter-number names that are symbols of the mathematics, not labels the authors made up (norms, spaces, harmonics ...).
# Part of the measurement shared with the domain pack: extend it there and here together, or the two sides differ.
SYMBOLS=('J2','J3','H2','H1','L1','L2','LQ','C3','SO','SE','R2')
PART=r"(?:\w+ed|given|shown|known|seen|found|made|taken|chosen|held|kept|set|built|drawn|written|obtained|run|solved|done)"
def feats(d,t):
    _numpy()
    P=[(s,p) for s,p in d['paras']]
    body=[(s,p) for s,p in P if s not in('front','other','nomen') and not p.startswith('Use of generative AI')]
    F={}
    fr=[' '.join(x for x in sents(p) if not re.search(r'E-mail|Universit|Manuscript|Grant|addresses|Corresponding|publication|Digital Object|Refereeing',x)) for s,p in P if s=='front']; ab=max(fr,key=lambda p:len(p)) if fr else ''
    if not 80<=len(W.findall(ab))<=450: ab=''
    S=[(s,x) for s,p in body for x in sents(p)]
    txt=' '.join(p for s,p in body); nw=len(W.findall(txt)); F['_nw']=nw; F['_glue']=1000*len(re.findall(r'[A-Za-z]{20,}',txt))/max(nw,1)
    k=lambda pat,tx=txt,fl=0,n=None: 1000*len(re.findall(pat,tx,fl))/max(n or len(W.findall(tx)),1)
    sl=np.array([len(W.findall(x)) for s,x in S]) if S else np.array([0])
    F['sent_len_mean']=sl.mean();F['sent_len_sd']=sl.std();F['sent_len_cv']=sl.std()/max(sl.mean(),1);F['sent_short_le8_pct']=100*(sl<=8).mean();F['sent_long_ge40_pct']=100*(sl>=40).mean()
    pl=np.array([len(W.findall(p)) for s,p in body]);ps=np.array([len(sents(p)) for s,p in body])
    F['para_words_median']=np.median(pl[pl>=15]) if (pl>=15).any() else np.nan; F['para_sents_mean']=ps[pl>=15].mean() if (pl>=15).any() else np.nan
    F['para_1sent_pct']=100*(ps[pl>=8]<=1).mean() if (pl>=8).any() else np.nan
    op=[re.sub('[^A-Za-z]','',x.split()[0]) for s,x in S]
    N=max(len(op),1); c=collections.Counter(op)
    for w in ['The','This','In','We','A','For','It','Because','Since','Therefore','Thus','However','To','On','Each','These','At','With','Note','As','When','If','Both','Only']: F['open_'+w+'_pct']=100*c[w]/N
    F['open_sameasprev_pct']=100*sum(a==b for a,b in zip(op,op[1:]))/N
    F['open_number_or_The_noun_value']=np.nan; F.pop('open_number_or_The_noun_value')
    toks=[w.lower() for w in W.findall(txt)][:4500]
    if len(toks)>=3000:
        toks=toks[:3000]
        g=collections.Counter(zip(toks,toks[1:],toks[2:],toks[3:])); F['rep4gram_pct_first3000w']=100*sum(v for v in g.values() if v>1)/len(toks)
        F['type_token_first3000w']=len(set(toks))/3000
    else: F['rep4gram_pct_first3000w']=F['type_token_first3000w']=np.nan
    t3=collections.Counter(' '.join(re.sub('[^a-z ]','',x.lower()).split()[:3]) for s,x in S); F['sent_first3_repeat_pct']=100*sum(v for v in t3.values() if v>=3)/N
    F['colon']=k(r'[a-z\])]:(?=\s)');F['semicolon']=k(r'[A-Za-z\d)\]%];(?=\s)');F['paren_open']=k(r'(?<!\w)\((?=[A-Za-z])(?!\w?\))'); F['paren_with_number']=k(r'\([^()]*?\d[^()]*?[A-Za-z%][^()]*\)|\([^()]*[A-Za-z]{2,}[^()]*\d[^()]*\)',re.sub(CITE,'',txt),0,nw)
    F['emdash']=k(r'—');F['hyphen_compound']=k(r'\b[A-Za-z]{2,}-[A-Za-z]{2,}(?:-[A-Za-z]+)*\b');F['hyphen_3part']=k(r'\b[A-Za-z]+-[A-Za-z]+-[A-Za-z]+\b')
    F['sent_with_semicolon_pct']=100*np.mean([bool(re.search(r'[A-Za-z\d)\]%];\s',x)) for s,x in S]) if S else np.nan
    F['passive']=k(r'\b(?:is|are|was|were|be|been|being)\s+(?:\w+ly\s+|not\s+|also\s+|then\s+)?'+PART+r'\b');F['we_our']=k(r'\b(?:we|our|us)\b',fl=re.I)
    sect=lambda n:' '.join(p for s,p in body if s==n)
    R,I,M,C=sect('results'),sect('intro'),sect('method'),sect('concl')
    ok=lambda x,n:len(W.findall(x))>=n
    a=len(re.findall(r'\b(?:was|were|had|did)\b',R));b=len(re.findall(r'\b(?:is|are|has|have|does|do)\b',R)); F['results_past_share_pct']=100*a/(a+b) if a+b>15 else np.nan
    a=len(re.findall(r'\b(?:was|were|had|did)\b',C));b=len(re.findall(r'\b(?:is|are|has|have|does|do)\b',C)); F['concl_past_share_pct']=100*a/(a+b) if a+b>4 else np.nan
    n1=lambda x,n:1000*len(nums(x))/len(W.findall(x)) if ok(x,n) else np.nan
    F['num_body']=n1(txt,1000);F['num_abstract']=n1(ab,80);F['num_intro']=n1(I,200);F['num_method']=n1(M,300);F['num_results']=n1(R,300);F['num_concl']=n1(C,60)
    F['words_abstract']=len(W.findall(ab)) or np.nan;F['words_concl']=len(W.findall(C)) if ok(C,60) else np.nan;F['words_intro']=len(W.findall(I)) if ok(I,200) else np.nan;F['words_results_share_pct']=100*len(W.findall(R))/nw if ok(R,300) else np.nan
    F['sents_with_2plus_num_pct_results']=100*np.mean([len(nums(x))>=2 for s,x in S if s=='results']) if ok(R,300) else np.nan
    F['sents_with_4plus_num_pct_results']=100*np.mean([len(nums(x))>=4 for s,x in S if s=='results']) if ok(R,300) else np.nan
    ns=nums(txt); sd=[len(re.sub(r'[.,;]','',n).lstrip('0')) for n in ns if '.' in n]
    F['dec_num']=1000*len(sd)/max(nw,1); F['sig_ge4_share_pct']=100*np.mean([x>=4 for x in sd]) if len(sd)>=10 else np.nan; F['sig_ge5']=1000*sum(x>=5 for x in sd)/max(nw,1); F['sig_mean_decimals']=np.mean(sd) if len(sd)>=10 else np.nan
    F['percent']=k(r'\d\s?%|\bpercent\b');F['x_of_y_counts']=k(r'\b(?:\d+|all|one|two|three|four|five|six|seven|eight|nine|ten) of (?:the |all )?(?:\d+|two|three|four|five|six|seven|eight|nine|ten|twelve)\b',fl=re.I);F['range_numbers']=k(r'\d\s?[–-]\s?\d',CITE.sub('',REFNUM.sub('',txt)),0,nw)+k(r'\b(?:from|between) \d\S* (?:\S+ )?(?:to|and) \d')
    F['ratio_factor']=k(r'\bfactor of\b|\btimes (?:the|that|as|larger|smaller|faster)\b|\bratio\b')
    for nm,x in [('intro',I),('method',M),('results',R),('concl',C)]: F['cite_'+nm]=k(CITE,x) if ok(x,200 if nm!='concl' else 60) else np.nan
    F['cite_body']=k(CITE);F['authors_named_etal']=k(r'\bet al\b')
    F['fig_mention']=k(r'\bFig(?:s?\.|ures?)\s*\d');F['table_mention']=k(r'\bTables?\s*[\dIVX]')
    fs=collections.Counter()
    for s,x in S:
        for m in set(re.findall(r'\bFig(?:s?\.|ures?)\s*(\d+)',x)): fs[m]+=1
    figs={n for a,n,_ in d['caps'] if a=='fig'}
    F['sents_per_cited_fig']=np.mean(list(fs.values())) if fs else np.nan;F['fig_cited_once_pct']=100*np.mean([v==1 for v in fs.values()]) if fs else np.nan
    F['fig_start_sentence_pct']=100*sum(bool(re.match(r'(Figure|Fig\.|Table)',x)) for s,x in S)/N
    F['as_shown_in']=k(r'\b(?:as )?(?:is|are)?\s?(?:shown|illustrated|depicted|given|presented|plotted|listed|summarized) in (?:Fig|Table)')
    cl=[len(W.findall(c)) for a,n,c in d['caps'] if a=='fig' and c]; F['fig_caption_words']=np.mean(cl) if len(cl)>=3 else np.nan
    ct=[len(W.findall(c)) for a,n,c in d['caps'] if a=='tab' and c]; F['tab_caption_words']=np.mean(ct) if ct else np.nan
    F['eq_density']=1000*d['neq']/max(nw,1); ne=txt.count('<EQ>'); F['where_after_eq_pct']=100*len(re.findall(r'<EQ> (?:where|in which|with)\b',txt))/ne if ne>=6 else np.nan
    F['eq_ref_mention']=k(r'\bEqs?\.\s*\(|\bEquations?\s*\(')
    for nm,p in dict(however=r'\bHowever\b',therefore=r'\b[Tt]herefore\b',thus=r'\b[Tt]hus\b',hence=r'\b[Hh]ence\b',moreover=r'\b(?:Moreover|Furthermore|In addition|Additionally|Besides)\b',note_that=r'\b[Nn]ote(?:d)? that\b',then=r'\bThen\b|\bNext,|\bFinally,|\bFirst,',in_order_to=r'\bin order to\b',although=r'\b(?:[Aa]lthough|[Ww]hile|[Ww]hereas)\b',forexample=r'\b[Ff]or (?:example|instance)\b|\bsuch as\b',because=r'\b[Bb]ecause\b',since=r'\b[Ss]ince\b',dueto=r'\b(?:due to|owing to|caused by|as a result of|results? from|leads? to|this is)\b',explain=r'\b(?:due to|because|owing to|caused by|attributed to|the reason|this is|explained by|results? from|since)\b',
        hedge=r'\b(?:may|might|could|can be seen|likely|possibly|appears?|seems?|suggests?|approximately|about|relatively|generally|typically|usually|often|almost|nearly)\b',eval_adj=r'\b(?:good|better|best|excellent|satisfactory|effective(?:ness|ly)?|significant(?:ly)?|clearly|very|quite|obvious(?:ly)?|much|well|superior|successful(?:ly)?|important|efficient(?:ly)?)\b',it_can_be_seen=r'\b(?:[Ii]t (?:can|is|should|may)(?: be)? (?:be |also )?(?:seen|noted|observed|clear|shown|noticed|found|worth|evident|assumed|important)|can be (?:seen|observed))',
        proposed=r'\b[Pp]roposed\b',present_method=r'\b[Tt]he present (?:\w+ )?(?:method|approach|design|algorithm|scheme|model|formulation|framework|analysis|work|paper|study|solution)\b',inthispaper=r'\b[Tt]his (?:paper|work|study|article|note)\b|\bthe paper\b',negation=r'\b(?:not|no|never|neither|nor|none|without|cannot)\b',only=r'\bonly\b',same=r'\b(?:the same|identical)\b',every_each=r'\b(?:every|each|all)\b',therefore_group=r'\b(?:[Tt]herefore|[Tt]hus|[Hh]ence|[Aa]ccordingly|[Cc]onsequently|[Ss]o that)\b',
        checks=r'\b(?:verif\w+|check(?:s|ed|ing)?|independent(?:ly)?|recomput\w+|re-?evaluat\w+|certif\w+|audit\w*|cross-check\w*|reproduc\w+|confirm\w*)\b',checks_strict=r'\b(?:recomput\w+|re-?evaluat\w+|independent (?:check|verif|propag|integrat|comput|evaluat|implement|solver|code)\w*|checked|audit\w*|cross-check\w*|separately (?:computed|written|implemented))\b',tolerance=r'\btoleranc\w+|\brounding\b|\bfloating[- ]point\b|\bdigits\b',baseline=r'\bbaselines?\b',bestknown=r'\bbest[- ]known\b|\bpublished\b|\bstate[- ]of[- ]the[- ]art\b',remark=r'\bRemark \d',theorem=r'\b(?:Theorem|Lemma|Proposition|Corollary) \d',case_num=r'\b[Cc]ases? \d+|\b[Ss]cenarios? \d+|\b[Ii]nstances? \d+',future=r'\b[Ff]uture (?:work|research|stud)\w*',is_defined=r'\b(?:is|are) (?:defined|given|expressed|written|denoted) (?:as|by)\b|\bdenotes?\b',assume=r'\bassum\w+',adverb_ly=r'\b\w{4,}ly\b',nominal_of_the=r'\bof the\b',the=r'\b[Tt]he\b',which=r', which\b',rather_than=r'\brather than\b|\binstead of\b',colon_list=r':\s*(?:\(?[ia1]\)|first)',respectively=r'\brespectively\b',compared=r'\bcompared (?:with|to)\b|\bin comparison\b',participle_tail=r', \w+ing\b',with_abs=r', with (?:a|the|an|no|\w+s)\b').items(): F[nm]=k(p)
    codes=collections.Counter(re.findall(r'\b(?!'+'|'.join(SYMBOLS)+r')[A-Z]{1,3}-?\d{1,3}[a-z]?\b',CITE.sub('',txt)));F['codes_repeated']=1000*sum(v for v in codes.values() if v>=4)/max(nw,1)
    lab=re.findall(r'\b[A-Z]{2,6}(?:[-–/][A-Za-z\d]+)*s?\b',txt);F['acronym_tokens']=1000*len(lab)/max(nw,1)
    fp=[sents(p)[0] for s,p in body if len(sents(p))>=3];lp=[sents(p)[-1] for s,p in body if len(sents(p))>=3]
    q=lambda X,f:100*np.mean([bool(f(x)) for x in X]) if len(X)>=6 else np.nan
    F['parafirst_figtable_pct']=q(fp,lambda x:re.search(r'\bFig|\bTable',x));F['parafirst_number_pct']=q(fp,nums);F['paralast_number_pct']=q(lp,nums);F['paralast_short_le12_pct']=q(lp,lambda x:len(W.findall(x))<=12)
    F['paralast_conclusive_pct']=q(lp,lambda x:re.search(r'\b(Therefore|Thus|Hence|[Tt]his (?:shows|indicates|means|is)|[Cc]onsequently|[Aa]s a result|[Tt]hese results|demonstrat|indicat|confirm)',x))
    F['runin_label_pct']=100*np.mean([bool(re.match(r'^(?:\d\. )?[A-Z][a-z\-]+(?: [A-Za-z\-]+){0,5}\. [A-Z]',p)) for s,p in body if len(W.findall(p))>=15]) if len(body)>5 else np.nan
    F['nheads']=len(d['heads']);rl=d['refs']
    return F,ab,txt,S
