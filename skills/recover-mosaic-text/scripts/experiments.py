"""Optional physical-model selection and conditional ambiguity checks."""
import numpy as np
from detect import detect
from raster import Raster
from inverse import Decoder
from model import Frame, sample

def sweep(im, sizes, grid=None, font=None,index=0,mode=5,radius=3,tolerance=0):
    """Compare geometry on common nonblank hits. Does not use candidate text."""
    trials=[]
    for size in dict.fromkeys(sizes):
        try:
            config=detect(im,size,grid)
            frame=Frame(im,config)
            with Raster(size,font,index,mode) as ras:
                d=Decoder(frame,ras,True,tolerance)
                gains=[]
                for b in range(min(3,len(frame.bubbles))):
                    info=d.align(b,radius)['alignment']
                    gains.append((info['score'],2*info['probes']))
                score,total=map(sum,zip(*gains))
                trials.append(dict(size=size,hits=score,possible=total,
                              rank=round(score/(total+4),5),grid=config['grid']))
                del d
        except (ValueError,OSError,RuntimeError) as err:
            trials.append(dict(size=size,rank=-1,error=str(err)))
    trials.sort(key=lambda item:item['rank'],reverse=True)
    return trials

def variants(frame,ras,rows,lines,max_per_slot=512):
    """After an exact run, replace each single slot and test the affected full line.
    Overlapping rows are combined before projection, as in the original check.
    """
    data=[]
    for i,(row,line) in enumerate(zip(rows,lines)):
        b=frame.bubbles[row['bubble']-1]
        x,y,a=frame.window(b)
        origin=round(4*b['x'])
        x=x-origin//4+ras.left
        base=row['base']
        sel=(y>=base-ras.base-1)&(y<base-ras.base+ras.side)
        y,a=y[sel],a[sel]
        top=base-ras.base
        neighbors=[]
        for j,other in enumerate(rows):
            if j==i or other['bubble']!=row['bubble']:continue
            offset=other['base']-base
            if abs(offset)<=ras.side+1:
                neighbors.append((offset,ras.line(lines[j],origin%4)))
        cache={}
        def test(t):
            if t in cache:return cache[t]
            ink=ras.line(t,origin%4)
            canvas=np.zeros((ras.side+2,max([ink.shape[1]]+[o.shape[1] for _,o in neighbors])),dtype='B')
            canvas[1:1+ras.side,:ink.shape[1]]=ink
            for delta,bitmap in neighbors:
                l=max(0,delta+1)
                r=min(ras.side+2,delta+1+ras.side)
                if r>l:
                    view=canvas[l:r,:bitmap.shape[1]]
                    np.maximum(view,bitmap[l-delta-1:r-delta-1],out=view)
            cache[t]=bool(np.array_equal(sample(canvas,frame.lut,x,y-top+1),a))
            return cache[t]
        j=0
        for k,p in enumerate(row['slots']):
            n=len(line)-len(row['slots'])+1 if p['kind']=='latin' else 1
            if p['count']>1:
                opts=p['candidates'][:max_per_slot]
                if not test(line):raise ValueError('Primary line fails local recheck. Inspect line pitch.')
                valid=[v for v in opts if test(line[:j]+v+line[j+n:])]
                data.append(dict(line=i+1,slot=k+1,token=line[j:j+n],valid=valid,
                   tested=len(opts),truncated=bool(p.get('truncated') or len(opts)<p['count'])))
            j+=n
    return data

