"""Pixel-only Chinese candidates and bounded recovery of embedded Latin runs."""
import math
import numpy as np
from raster import charset
from latin import search

# A broad tie-ordering prior for the editable draft only. Never used in likelihoods.
PREF = ('的了一是在不有我这他为之来以个中上人到和大地也子时道出而要于就下得可你'
        '年生自会那后能对着事其里所去行过家用发天如然作方成者多日都三小军二无'
        '同么经法当起与好看学进种将还分此心前面又定见只主没公从使情长理本明'
        '力把想实知全次关机比相应民两文做等开正向对处给问加果新现变内度体化感由')
PUNCT = '，。？！、～（）“”‘’：；　'

def prefer(chars):
    return ''.join(sorted(chars,key=lambda c:PREF.index(c) if c in PREF else
                          len(PREF)+PUNCT.index(c) if c in PUNCT else 1000))

class Decoder:
    def __init__(self,frame,ras,common=False,tolerance=0,green=False):
        self.frame=frame
        self.r=ras
        self.size=ras.size
        self.tol=tolerance
        self.green=green
        self.lut=frame.lut
        chars=charset(not common)
        valid=ras.supports(chars)&(ras.advance(chars)==ras.size)
        self.s=''.join(c for c,ok in zip(chars,valid) if ok)
        self.small=sum(bool(ok) for ok in valid[:len(charset(False))])
        if self.small<100:
            raise ValueError('No usable full-width Chinese set for this font.')
        self.tiles={}
        self.edges={}
        self.ids=np.arange(len(self.s),dtype='i')
        self._glyph(0)
        self.cache={}
    def _glyph(self,phase):
        if phase not in self.tiles:
            tiles=self.r.glyphs(self.s,phase)
            nz=np.nonzero(tiles.any(axis=0))
            self.tiles[phase]=tiles
            self.edges[phase]=(int(nz[1].min())-self.r.left,int(nz[1].max())-self.r.left,
                               int(nz[0].min())-self.r.base,int(nz[0].max())-self.r.base)
        return self.tiles[phase]
    def band(self,bi,base):
        x,y,a=self.frame.window(self.frame.bubbles[bi])
        low,high=self.edges[0][2:]
        use=(y-base>low-1)&(y-base<high+1)
        return x,y[use]-base,a[use]
    def taps(self,bi,base,start):
        phase=round(4*start)%4
        tiles=self._glyph(phase)
        lo,hi,_,_=self.edges[phase]
        X,Y,obs=self.band(bi,base)
        u=X-math.floor(start)
        # Omit any bilinear footprint possibly shared with either neighbour.
        q=(np.floor(u)>hi-self.size)&(np.ceil(u)<lo+self.size)&(u>=0)&(u<=self.size-1)
        x=np.rint((u[q]+self.r.left)*16).astype('i')
        y=np.rint((Y+self.r.base)*16).astype('i')
        raw=obs[:,q].reshape(-1,3)
        if len(raw)==0:
            return tiles,[],0
        xx,yy=np.meshgrid(x,y)
        taps=[]
        for i in np.argsort(-raw[:,1]):
            a,b=xx.flat[i],yy.flat[i]
            term=[]
            for m,n in ((0,0),(0,1),(1,0),(1,1)):
                w=(16-abs(a%16-m*16))*(16-abs(b%16-n*16))
                if w: term.append((b//16+n,a//16+m,w))
            taps.append((raw[i],term))
        return tiles,taps,int(np.count_nonzero(raw[:,1]>self.tol))
    def hit(self,bi,base,start,quick=False):
        key=(bi,base,start,quick)
        if key in self.cache:return self.cache[key]
        tiles,taps,ink=self.taps(bi,base,start)
        ids=self.ids[:self.small] if quick else self.ids
        if not taps or (not ink and quick):
            return '',ink,len(taps)
        for ref,term in taps:
            for c in ((1,) if self.green else (1,0,2)):
                total=sum(self.lut[tiles[ids,v,u],c]*w for v,u,w in term)
                ids=ids[np.abs((total+255)//256-ref[c])<=self.tol]
                if not len(ids):break
            if not len(ids):break
        out=(''.join(self.s[i] for i in ids),ink,len(taps))
        self.cache[key]=out
        return out
    def nearest(self,bi,base,start):
        tiles,taps,ink=self.taps(bi,base,start)
        if not taps:return []
        error=np.zeros(len(tiles),dtype='i')
        for ref,term in taps:
            for ch in ((1,) if self.green else (1,0,2)):
                total=sum(self.lut[tiles[:,v,u],ch]*w for v,u,w in term)
                error+=abs((total+255)//256-ref[ch])
        return [[self.s[i],int(error[i])] for i in np.argsort(error,kind='stable')[:6]]
    def align(self,bi,radius=4):
        """Score non-empty observed slots only. Return runner-up to flag weak ties."""
        b=self.frame.bubbles[bi]
        origin=b['x'],b['base']
        probes=[(i,j) for i,n in enumerate(b['lengths'][:3]) for j in range(min(n,7))]
        def score(x,y):
            good=0
            for i,j in probes:
                cand,ink,n=self.hit(bi,y+b['pitch']*i,x+j*self.size,True)
                if cand and ink:good+=1 if len(cand)>3 else 2
            return good
        init=score(*origin)
        trials=[(init,0,*origin)]
        if radius and init<1.6*len(probes):
            for dx in range(-radius,radius+1):
                for dy in range(-radius,radius+1):
                    if not dx and not dy:continue
                    x,y=origin[0]+dx,origin[1]+dy
                    if x<0 or y<0:continue
                    trials.append((score(x,y),-abs(dx)-abs(dy),x,y))
        trials.sort(reverse=True)
        best=trials[0]
        if best[0]>=min(4,2*len(probes)) and best[0]>init:
            b.update(x=best[2],base=best[3])
        b['alignment']={'probes':len(probes),'initial':init,'score':best[0],
                        'runner_up':trials[1][0] if len(trials)>1 else None}
        return b
    def slot(self,bi,base,start):
        chars,ink,n=self.hit(bi,base,start)
        # Avoid quadratic sorting cost for near-empty cells.
        choices=prefer(chars)
        item=dict(x=start,kind='han',count=len(chars),cells=n,ink=ink,candidates=choices)
        if not chars:item['nearest_l1']=self.nearest(bi,base,start)
        return item
    def gaps(self,bi,base,x,count,prefix):
        # Seek the longest compatible suffix under all four subpixel phases.
        last=x+(count-1)*self.size
        scored=[]
        for q in range(-4*self.size,4*self.size+1):
            right=last+q/4
            first=right
            score=0
            length=0
            while first>=x+max(prefix-1,0)*self.size+4:
                c,ink,_=self.hit(bi,base,first,True)
                if not c:break
                length+=1
                score+=1+(len(c)<=3)
                first-=self.size
            if length<2:continue
            first+=self.size
            for j in range(prefix,max(-1,prefix-3),-1):
                begin=x+j*self.size
                if 4<=first-begin<=6*self.size:
                    scored.append((score+1.8*j,-abs(q),j,first,length))
        return sorted(scored,reverse=True)
    def decode_line(self,bi,row,alphabet='letters',limit=30000):
        b=self.frame.bubbles[bi]
        x,base,n=b['x'],b['base']+b['pitch']*row,b['lengths'][row]
        piece=lambda a,k:[self.slot(bi,base,a+j*self.size) for j in range(k)]
        guess=piece(x,n)
        failed=[j for j,z in enumerate(guess) if z['count']==0]
        explicit=b.get('mixed',{}).get(str(row+1))
        details={}
        if explicit or (len(failed)>=2 and n>=4 and alphabet!='off'):
            if explicit:
                cand=[(0,0,int(explicit['before']),float(explicit['end']),int(explicit['after']))]
            elif len(failed)>=n-1 and n>=6:
                cand=[]
            else:
                cand=self.gaps(bi,base,x,n,failed[0])
            X,Y,A=self.band(bi,base)
            if self.green:
                tab=np.repeat(self.lut[:,1:2],3,axis=1)
                A=np.repeat(A[:,:,1:2],3,axis=2)
            else:tab=self.lut
            for _,_,j,end,k in cand[:3]:
                start=x+self.size*j
                if not start<end or j<0 or k<0:raise ValueError('Check mixed segment bounds.')
                result=search(self.r,tab,X,Y,A,start,end,alphabet=alphabet if alphabet!='off' else 'letters',
                              limit=limit,tolerance=self.tol)
                details={'before':j,'end':end,'after':k,'visited':result['visited'],
                         'truncated':result['truncated'],'start':start}
                if result['matches'] or explicit:
                    lat=dict(x=start,kind='latin',count=len(result['matches']),
                             candidates=result['matches'],truncated=result['truncated'],cells=result['cells'])
                    guess=piece(x,j)+[lat]+piece(end,k)
                    if result['matches']:b.setdefault('mixed',{})[str(row+1)]={'before':j,'end':end,'after':k}
                    break
        return dict(bubble=bi+1,row=row+1,base=base,slots=guess,search=details)

