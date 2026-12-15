import unittest
from basket3x3.pose_pressure import assess, teams, window


def person(track, x, raised=False):
    joints = [[x, 50, .9] for _ in range(11)]
    for i in (9, 10):
        joints[i][1] = 20 if raised else 70
    return dict(track=track, side='team' if track==1 else 'opponent',
                box=[x-10, 0, x+10, 100], joints=joints)


def sample(*defenders):
    return dict(anchor=1,frames=[dict(time_s=t,people=[person(1,0,True),*defenders]) for t in (1,1.04)])


class PosePressureTest(unittest.TestCase):
    def test_defender_required(self):
        self.assertEqual(assess(sample())['label'],'unknown')
        self.assertEqual(assess(sample(person(2,150)))['label'],'unknown')
        self.assertEqual(assess(sample(person(2,150),person(3,180),person(4,230)))['label'],'open')

    def test_raised_hand_must_persist(self):
        data=sample(person(2,40,True))
        self.assertEqual(assess(data)['label'],'contested')
        data['frames'][1]['people'][1]=person(3,40,True)
        self.assertEqual(assess(data)['label'],'unknown')
        self.assertEqual(assess(sample(person(2,45)))['label'],'light')

    def test_missing_wrist_is_not_lowered(self):
        d=person(2,30)
        d['joints'][9][2]=0
        self.assertEqual(assess(sample(d))['label'],'unknown')

    def test_no_free_throw_or_uncertain_anchor(self):
        row={'shot':dict(original_type='free_throw',original_zone='unknown',uncertain=True)}
        self.assertEqual(window(row),([], 'free_throw'))
        row['shot']['original_type']='unknown'
        self.assertEqual(window(row),([], 'timing'))

    def test_conflicting_jerseys(self):
        boxes=[dict(track_id=4,time_s=1,kit_candidate=s,**{'class':'person'})
               for s in ['team','opponent']*4]
        self.assertEqual(teams({'objects':boxes},1),{})


class AdaptivePoseTest(unittest.TestCase):
    def test_occlusion_and_retiming(self):
        from basket3x3.pose_pressure import motion_window
        frames=[]
        for t in (9.35,9.39,9.43,9.47):
            player=person(1,10,True)
            for wrist in (9,10):
                player['joints'][wrist][1]=45 if t==9.35 else 20
            frames.append(dict(time_s=t,people=[] if t==9.43 else [player]))
        data=dict(frames=frames,anchor=10,roi=True)
        motion=motion_window(data)
        self.assertEqual(motion['samples'],2)
        self.assertEqual(motion['start'],9.39)
        self.assertEqual(assess(data)['shooter'],1)
        frames[-1]['time_s']=9.7
        self.assertIsNone(motion_window(data))

    def test_ambiguous_players_remain_unknown(self):
        from basket3x3.pose_pressure import motion_window
        data=sample()
        for frame in data['frames']:
            for track in (1,2):
                p=person(track,10,True)
                p['side']='team'
                p['joints'][7][1]=35
                frame['people'].append(p)
        self.assertIsNone(motion_window(data))

    def test_crop_mapping(self):
        from basket3x3.pose_pressure import match, regions
        import numpy as np
        from unittest.mock import Mock
        boxes=[dict(track_id=9,xyxy=[120,80,160,180],**{'class':'person'})]
        image=np.zeros((200,220,3),np.uint8)
        _,left,top,crop=next(regions(image,boxes,{9:'team'}))
        self.assertLess(top,80)
        result=Mock()
        result.boxes.xyxy.cpu.return_value.tolist.return_value=[[120-left,80-top,160-left,180-top]]
        result.keypoints.data.cpu.return_value.tolist.return_value=[[[130-left,90-top,.9]]*17]
        mapped=match(boxes,{9:'team'},result,left,top)
        self.assertEqual(mapped[0]['joints'][9][:2],[130,90])
        self.assertEqual(mapped[0]['box'],boxes[0]['xyxy'])

    def test_uncertain_anchor_does_not_cross_cut(self):
        frames=[dict(time_s=t) for t in range(12)]
        row=dict(shot=dict(uncertain=True,anchor=5,original_type='layup',original_zone='near'),
                 segments=[dict(interval=[3,6],frames=frames[3:6]),dict(interval=[6,12],frames=frames[6:])])
        self.assertEqual(window(row)[1],'timing')
        selected,segment=window(row,True)
        self.assertEqual(segment['interval'],[3,6])
        self.assertEqual([f['time_s'] for f in selected],[3,5])
