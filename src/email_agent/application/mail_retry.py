"""Conservative retry timing from typed transport signals, never message text."""
import math,time
from email.utils import parsedate_to_datetime

def retry_seconds(error,default=60,now=None):
 now=time.time() if now is None else now
 values=[]
 due=getattr(error,'retry_at',None)
 if type(due) in (int,float) and math.isfinite(due):values.append(due-now)
 after=getattr(error,'retry_after',None)
 if type(after) in (int,float) and math.isfinite(after):values.append(after)
 response=getattr(error,'resp',None)
 if response is None:response=getattr(error,'response',None)
 headers=getattr(response,'headers',response)
 if hasattr(headers,'get'):
  header=headers.get('retry-after') or headers.get('Retry-After')
  if header is not None:
   try:values.append(float(header))
   except (ValueError,TypeError):
    try:values.append(parsedate_to_datetime(header).timestamp()-now)
    except (ValueError,TypeError,OverflowError):pass
 valid=[v for v in values if math.isfinite(v) and v>0]
 return min(86400,max(1,max(valid))) if valid else default
