"""One forward model for observation, lookup and independent full-run checks."""
import numpy as np
from PIL import Image

BASE = [157, 242, 159]
DARK = np.array([
    [0,7,15,22,30,37,43,50,58,65,72,80,87,96,104,116,135],
    [0,12,24,35,48,59,70,81,94,105,117,129,142,156,170,188,220],
    [0,8,15,22,30,37,44,51,59,66,73,81,88,97,106,117,137]
], dtype=np.int32).T

def load_image(path):
    with Image.open(path) as im:
        im.load()
        return np.asarray(im.convert('RGB'))

def coords(width, n):
    if not 1 <= n <= width:
        raise ValueError("Invalid grid. Enter the number of cells, not their size.")
    return np.floor(((np.arange(n)+.5)*width/n-.5)*16)/16

def sample(data, lut, x, y):
    """Project a 2D alpha plane using quantized source points, black outside."""
    u, v = np.rint(x*16).astype('i'), np.rint(y*16).astype('i')
    total = 0
    for i in (0,1):
        for j in (0,1):
            a, b = u//16+i, v//16+j
            valid = ((a>=0)&(a<data.shape[1]))[None,:] & ((b>=0)&(b<data.shape[0]))[:,None]
            w = (16-abs(u%16-i*16))[None,:]*(16-abs(v%16-j*16))[:,None]
            coverage = data[b.clip(0,data.shape[0]-1)[:,None], a.clip(0,data.shape[1]-1)]
            total = total + (w * valid)[...,None]*lut[coverage]
    return (total+255)//256

class Frame:
    def __init__(self, im, config):
        self.im = im
        h,w = im.shape[:2]
        nx,ny = config['grid']
        self.x, self.y = coords(w,nx), coords(h,ny)
        # A 3x3 median rejects local marks in an otherwise uniform tile.
        rad = config.get('radius', int(min(w/nx,h/ny)>=6))
        if rad not in (0,1,2):
            raise ValueError('radius must be 0, 1 or 2')
        ix, iy = np.floor(self.x+.5).astype(int), np.floor(self.y+.5).astype(int)
        d = range(-rad,rad+1)
        pixels = np.stack([im[(iy+j).clip(0,h-1)[:,None],(ix+i).clip(0,w-1)] for i in d for j in d])
        med = np.median(pixels,axis=0).astype('i')
        self.stable = np.all(pixels==med,axis=(0,3))
        self.bg = np.array(config.get('background',BASE),dtype='i')
        self.lut = np.array(config.get('lut',DARK),dtype='i')
        if self.bg.shape!=(3,) or self.lut.shape!=(17,3) or self.lut[0].any():
            raise ValueError('Expected background RGB and a 17x3 darkness LUT starting at zero')
        self.target = self.bg-med
        self.bubbles = config['bubbles']
        if not self.bubbles:
            raise ValueError('No bubbles. Use a manually measured config.')
        for b in self.bubbles:
            l,t,r,z = b['box']
            if not (0<=l<r<=nx and 0<=t<z<=ny and b['lengths'] and min(b['lengths'])>=1
                    and 0<=b['x']<w and 0<=b['base']<h and b['pitch']>0):
                raise ValueError('Invalid bubble box, baseline, pitch or lengths')
    def window(self,b):
        l,t,r,z = b['box']
        return self.x[l:r],self.y[t:z],self.target[t:z,l:r]

def verify(frame, raster, lines):
    """Compare ALL selected cells, including crossings, blank rows and trailing space."""
    want = sum(len(b['lengths']) for b in frame.bubbles)
    if len(lines)!=want:
        raise ValueError(f'Expected {want} nonempty text lines in display order, got {len(lines)}')
    stats = []
    k=0
    for bi,b in enumerate(frame.bubbles):
        xs,ys,ref=frame.window(b)
        plane=np.zeros(frame.im.shape[:2],np.uint8)
        widths=[]
        for row in range(len(b['lengths'])):
            line=lines[k]
            k+=1
            if not line or len(line)>4096 or not raster.supports(line).all():
                raise ValueError(f'Line {k} blank, too long or containing unsupported glyphs')
            pos=round(b['x']*4)
            left=pos//4-raster.left
            top=b['base']+row*b['pitch']-raster.base
            strip=raster.line(line,pos%4)
            w=float(raster.advance(line).sum())
            widths.append(round(w,3))
            if b['x']+w>xs[-1]+max(raster.size,frame.im.shape[1]/len(frame.x)):
                raise ValueError(f'Line {k} extends beyond its verification box')
            x0,y0=max(0,left),max(0,top)
            x1=min(plane.shape[1],left+strip.shape[1])
            y1=min(plane.shape[0],top+strip.shape[0])
            if x1<=x0 or y1<=y0:
                raise ValueError(f'Line {k} outside image')
            view=plane[y0:y1,x0:x1]
            np.maximum(view,strip[y0-top:y1-top,x0-left:x1-left],out=view)
        pred=sample(plane,frame.lut,xs,ys)
        delta=abs(pred-ref)
        bad=delta.max(-1)>0
        ink=np.any(ref!=0,axis=-1)
        l,t,r,z=b['box']
        mismatches=[]
        for j,i in np.argwhere(bad)[:20]:
            mismatches.append(dict(cell=[int(l+i),int(t+j)],observed=(frame.bg-ref[j,i]).tolist(),
                predicted=(frame.bg-pred[j,i]).tolist()))
        stats.append(dict(bubble=bi+1,cells=int(bad.size),exact=int((~bad).sum()),ink=int(ink.sum()),
                          exact_ink=int((ink & ~bad).sum()),max_error=int(delta.max()),l1=int(delta.sum()),
                          heterogeneous_centers=int((~frame.stable[t:z,l:r]).sum()),
                          widths=widths,first_mismatches=mismatches))
    sums={key:sum(st[key] for st in stats) for key in ['cells','exact','ink','exact_ink','l1','heterogeneous_centers']}
    sums['max_error']=max(st['max_error'] for st in stats)
    sums['bubbles']=stats
    return sums

