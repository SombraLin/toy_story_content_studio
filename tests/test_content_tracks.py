import unittest
from studio.content_tracks import frames,milliseconds,motion_track

def frame(pose,ticks=2):return bytes(7)+bytes(pose)+bytes([ticks,0,2,1])
class MotionTrackTests(unittest.TestCase):
 def test_whole_chapter_holds_and_only_moves_during_dialogue(self):
  pose=bytes([10]*48);other=bytes([20]*48);raw=frame(pose)+frame(other)+frame(pose)
  compiled,meta=motion_track(5000,[{'startMs':1021,'limitEndMs':2000,'raw':raw}],pose)
  parts=frames(compiled);self.assertEqual(milliseconds(parts),5000);self.assertEqual(meta['duration_ms'],5000)
  cursor=0;moves=[]
  for row in parts:
   self.assertEqual(row[57:59],b'\xfc\xfc')
   if row[7:55]!=pose:moves.append(cursor)
   cursor+=milliseconds([row])
  self.assertEqual(moves,[1150]);self.assertLessEqual(len(compiled),512*1024)
 def test_boundary_collision_and_endpoint_mismatch_rejected(self):
  pose=bytes(48);raw=frame(pose,20)
  with self.assertRaises(ValueError):motion_track(3000,[{'startMs':101,'limitEndMs':1100,'raw':raw}],pose)
  with self.assertRaises(ValueError):motion_track(3000,[{'startMs':0,'limitEndMs':1000,'raw':frame(bytes([3]*48))}],pose)
 def test_quiet_chapter_has_full_idle_track(self):
  raw,meta=motion_track(229967,[],bytes(48));self.assertEqual(milliseconds(frames(raw)),230000);self.assertTrue(all(row[7:55]==bytes(48) for row in frames(raw)))

 def test_native_first_movement_is_preserved_with_original_speed(self):
  idle=bytes([10]*48);moved=bytes([70]*48)
  source=frame(moved,6)+frame(idle,4)
  raw,meta=motion_track(2000,[{'startMs':0,'limitEndMs':1000,'raw':source}],idle)
  rows=frames(raw);self.assertEqual(rows[0][7:55],moved);self.assertEqual(rows[0][55],6)
  self.assertEqual(rows[1][7:55],idle);self.assertEqual(milliseconds(rows),2000)
