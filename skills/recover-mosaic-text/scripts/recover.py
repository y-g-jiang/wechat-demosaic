"""Windows screenshot inversion. No calls to remote services."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

from detect import detect
from inverse import Decoder, PUNCT
from model import Frame, load_image, verify
from raster import Raster, charset

def save(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,default=lambda o:o.item())+'\n',encoding='utf8')

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def text_lines(path):
    return [v for v in Path(path).read_text(encoding='utf-8-sig').splitlines() if v.strip()]

def build_draft(rows):
    """A placeholder from a frequency tie order. No statement of correctness."""
    mask, drafts, hints=[],[],[]
    prior_common=set(charset(False))
    for j,row in enumerate(rows):
        col,guess,summary='','',''
        for n,item in enumerate(row['slots']):
            options=item['candidates']
            han=item['kind']=='han'
            only=len(options)==1 and not item.get('truncated')
            if only:
                token=options[0]
                col+=token
                summary+=token
            else:
                col+='□' if han else '〈…〉'
                token=options[0] if options else '□'
                if not options:
                    label='无解'
                    if item.get('nearest_l1'):label+=' 近似'+''.join(p[0] for p in item['nearest_l1'])
                elif not han:
                    label='/'.join(options[:20])
                else:
                    c=''.join(v for v in options if v in prior_common)
                    if not c:c=options
                    k=''.join(v for v in c if v in PUNCT)
                    t=''.join(v for v in c if v not in PUNCT)
                    label=t[:16]+('…' if len(t)>16 else '')+k.replace('　','␣')
                if item.get('truncated'):label+=' 搜索未完'
                summary+='【'+label+'】'
            guess+=token
        mask.append(col)
        drafts.append(guess)
        hints.append(f"{j+1:02d} ({row['bubble']}.{row['row']}) "+summary)
    return mask,drafts,hints

def report(result):
    print(f"RGB exact {result['exact']}/{result['cells']} | non-background {result['exact_ink']}/{result['ink']} | max {result['max_error']} | L1 {result['l1']}")
    if result['l1']:
        for b in result['bubbles']:
            if b['l1']:print('bubble',b['bubble'],'mismatches',b['cells']-b['exact'],b['first_mismatches'][:2])

def audit(rows,lines):
    res={'unique_han':0,'han':0,'punct':0,'unique_punct':0,'latin_runs':0,'out_of_set':[],'ambiguous':[]}
    for i,(row,text) in enumerate(zip(rows,lines)):
        slots=row['slots']
        j=0
        for k,p in enumerate(slots):
            islatin=p['kind']=='latin'
            nch=len(text)-len(slots)+1 if islatin else 1
            token=text[j:j+max(0,nch)]
            j+=max(0,nch)
            ok=bool(token) and (token in p['candidates'])
            info={'line':i+1,'slot':k+1,'proposed':token,'n':p['count']}
            if not ok:res['out_of_set'].append(info)
            elif islatin:res['latin_runs']+=1
            else:
                cat='punct' if token in PUNCT else 'han'
                res[cat]+=1
                res['unique_'+cat]+=int(p['count']==1)
            if p['count']>1:res['ambiguous'].append(info)
        if j!=len(text):res['out_of_set'].append(dict(line=i+1,issue='slot count changed'))
    return res

def run(args):
    out=Path(args.out)
    out.mkdir(parents=True,exist_ok=True)
    path=Path(args.image)
    im=load_image(path)
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    if args.scan_sizes:
        if args.config or args.size or args.inspect:
            raise ValueError('Use --scan-sizes with automatic detection only.')
        from experiments import sweep
        trials=sweep(im,args.scan_sizes,args.grid,args.font,args.face or 0,args.mode or 5,
                     args.align if args.align is not None else 3,args.tolerance)
        save(out/'sizes.json',trials)
        print('size trials',trials[:3])
        if trials[0]['rank']<.12:
            raise ValueError('Weak size match. Check grid, foreground and font before assuming a layout.')
        args.size=trials[0]['size']
    if args.config:
        cfg=read(args.config)
        if cfg.get('image_hash',digest)!=digest and not args.transfer:
            raise ValueError('Config came from another image; re-detect, or explicitly use --transfer.')
    else:
        cfg=detect(im,args.size or 22,args.grid)
    cfg['image_hash']=digest
    cfg['dimensions']=[im.shape[1],im.shape[0]]
    cfg['size']=args.size or cfg.get('size',22)
    if args.grid:cfg['grid']=args.grid
    if args.radius is not None:cfg['radius']=args.radius
    cfg.setdefault('font','msyh.ttc')
    if args.font:cfg['font']=args.font
    if args.mode is not None:cfg['mode']=args.mode
    if args.face is not None:cfg['index']=args.face
    print('image',cfg['dimensions'],'grid',cfg['grid'],'bubbles',len(cfg['bubbles']))
    for warning in cfg.get('diagnostics',{}).get('warnings',[]):print('WARNING',warning)
    if args.inspect or not cfg['bubbles']:
        save(out/'layout.json',cfg)
        if not cfg['bubbles']:raise ValueError('No layout found; supply measured boxes in layout.json')
        return 0
    frame=Frame(im,cfg)
    with Raster(cfg['size'],cfg['font'],cfg.get('index',0),cfg.get('mode',5),cfg.get('grid_fit',0)) as ras:
        if args.anchors:
            from calibrate import fit
            frame.lut,info=fit(ras,frame.lut,frame.x,frame.y,frame.target,read(args.anchors))
            print('calibration',info)
            save(out/'fit.json',info)
            frame.lut=np.asarray(frame.lut,dtype='i')
            cfg['calibration']=info
        cfg['lut']=frame.lut.tolist()
        if args.verify:
            lines=text_lines(args.verify)
            result=verify(frame,ras,lines)
            result['image_hash']=digest
            if args.audit:
                db=read(args.audit)
                if db['image_hash']!=digest:raise ValueError('Audit candidates from a different image')
                if len(db['lines'])!=len(lines):raise ValueError('Candidate row count differs from the verification layout.')
                result['audit']=audit(db['lines'],lines)
                print('conditional counts',{k:v for k,v in result['audit'].items() if isinstance(v,int)})
                if result['audit']['out_of_set']:print('outside candidates',result['audit']['out_of_set'][:5])
                elif args.variants and result['l1']==0:
                    from experiments import variants
                    result['substitutions']=variants(frame,ras,db['lines'],lines)
                    print('ambiguous slots reprojected',len(result['substitutions']))
            save(out/'verification.json',result)
            report(result)
            return 0 if result['l1']==0 else 2
        d=Decoder(frame,ras,args.common,args.tolerance,args.green)
        alignment=args.align if args.align is not None else (0 if args.config else 4)
        rows=[]
        for bi,b in enumerate(frame.bubbles):
            if alignment:d.align(bi,alignment)
            for j in range(len(b['lengths'])):
                rows.append(d.decode_line(bi,j,args.alphabet,args.limit))
        save(out/'layout.json',cfg)
        slots=[q for line in rows for q in line['slots']]
        counts=dict(glyphs=len(d.s),fullwidth=sum(p['kind']=='han' for p in slots),
            single_fullwidth=sum(p['kind']=='han' and p['count']==1 for p in slots),
            unavailable=sum(p['count']==0 for p in slots),truncated=sum(bool(p.get('truncated')) for p in slots))
        print(counts)
        db=dict(image_hash=digest,tolerance=args.tolerance,channels='G' if args.green else 'RGB',
                alphabet=args.alphabet,summary=counts,lines=rows)
        mask,drafts,hints=build_draft(rows)
        for filename,lines in [('mask.txt',mask),('draft.txt',drafts),('choices.txt',hints)]:
            (out/filename).write_text('\n'.join(lines)+'\n',encoding='utf8')
        print('\n'.join(hints))
        if not counts['unavailable']:
            try:
                result=verify(frame,ras,drafts)
                print('First candidate per slot, unreviewed:')
                report(result)
                db['unreviewed_draft']=result
            except ValueError as err:print('Draft not verified:',err)
        if counts['unavailable'] or counts['truncated']:
            print('WARNING: incomplete. Do not report unique text. Inspect nearest_l1, layout and mixed runs.')
        save(out/'candidates.json',db)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('image')
    p.add_argument('-o','--out',required=True,help='Private scratch output directory')
    p.add_argument('--inspect',action='store_true',help='Detect geometry only')
    p.add_argument('--config',help='Layout JSON, defaults to no alignment search')
    p.add_argument('--transfer',action='store_true',help='Allow layout from another image')
    p.add_argument('--size',type=int)
    p.add_argument('--scan-sizes',nargs='+',type=int,help='Compare integer font sizes, largest normalized nonblank hit score wins')
    p.add_argument('--variants',action='store_true',help='With --audit, test substitutions after exact full-line match')
    p.add_argument('--font')
    p.add_argument('--face',type=int)
    p.add_argument('--mode',type=int,choices=range(1,6))
    p.add_argument('--grid',nargs=2,type=int,metavar=('NX','NY'))
    p.add_argument('--align',type=int,choices=range(13),metavar='RADIUS')
    p.add_argument('--radius',type=int,choices=[0,1,2],help='Median observation radius in image pixels')
    p.add_argument('--common',action='store_true')
    p.add_argument('--green',action='store_true',help='Use only G for candidate search; verification remains RGB')
    p.add_argument('--tolerance',type=int,choices=range(17),default=0,metavar='0..16')
    p.add_argument('--alphabet',default='letters',help='letters, alnum, ascii, digits, off or printable custom alphabet')
    p.add_argument('--limit',type=int,default=30000,help='Latin search prefix budget per attempt')
    p.add_argument('--anchors',help='Calibration substrings JSON')
    p.add_argument('--verify',help='UTF-8 text file, one line per physical display line')
    p.add_argument('--audit',help='Optional candidates.json with --verify')
    a=p.parse_args()
    if a.variants and not a.audit:p.error('--variants requires --audit')
    if a.audit and not a.verify:p.error('--audit requires --verify')
    if a.verify and not a.config:p.error('--verify requires the layout saved by the decoding run')
    if a.verify and a.anchors:p.error('Freeze calibration before verification.')
    return run(a)

if __name__=='__main__':
    try:
        sys.exit(main())
    except (ValueError,KeyError,TypeError,OSError,RuntimeError) as exc:
        print('ERROR:',exc,file=sys.stderr)
        sys.exit(1)
