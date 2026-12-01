"""Single-frame court calibration experiment using independently marked landmarks."""
import cv2
import numpy as np


def fit_frame(data):
    if not isinstance(data,dict) or not {'image_size','fit','holdout','pts','segment'}<=data.keys():
        raise ValueError('Calibration requires dimensions, fit and holdout points, PTS and segment')
    width,height=data['image_size']
    if width<=0 or height<=0 or type(data.get('pts'))!=int or not data.get('segment'):
        raise ValueError('Supply source dimensions, decoded frame PTS and camera segment')
    groups=[]
    for key,minimum in [('fit',4),('holdout',2)]:
        pairs=np.asarray(data[key],dtype=float)
        if pairs.ndim!=2 or pairs.shape[1]!=4 or len(pairs)<minimum or not np.isfinite(pairs).all():
            raise ValueError(f'{key} requires at least {minimum} [x_px,y_px,x_m,y_m] landmarks')
        if np.any(pairs<0) or np.any(pairs[:,0]>=width) or np.any(pairs[:,1]>=height) or np.any(pairs[:,2:]>[15,11]):
            raise ValueError('Landmarks outside image or playing surface')
        groups.append(pairs)
    all_pts=np.vstack(groups)
    if any(len(np.unique(all_pts[:,s],axis=0))!=len(all_pts) for s in (slice(0,2),slice(2,4))):
        raise ValueError('Fit and check landmarks must be distinct')
    fit,holdout=groups
    matrix,_=cv2.findHomography(fit[:,:2],fit[:,2:],method=0)
    if matrix is None or not np.isfinite(matrix).all() or np.linalg.matrix_rank(matrix)<3:
        raise ValueError('Degenerate landmark geometry')
    projected=cv2.perspectiveTransform(holdout[:,:2].reshape(-1,1,2),matrix).reshape(-1,2)
    residuals=np.linalg.norm(projected-holdout[:,2:],axis=1)
    if not np.isfinite(residuals).all():raise ValueError('Unusable projection')
    return dict(pts=data['pts'],segment=data['segment'],units='meters',image_to_court=matrix.tolist(),
                validation_points=len(holdout),errors_m=residuals.tolist(),max_error_m=float(max(residuals)),
                scope='Supplied frame only. Inspect held-out error before interpreting coordinates.')
