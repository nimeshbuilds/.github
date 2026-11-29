import copy
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import render


def brief():
    return {"title":"Weekly security brief","window_start":"2026-11-23","window_end":"2026-11-29",
            "coverage":"Synthetic renderer test only",
            "chapters":[{"title":"Review status","narration":"One fixture passed. Deployment is unknown.",
                         "metrics":[{"label":"Checks","value":1,"unit":"check"},{"label":"Recovery","value":None}],
                         "sources":[{"type":"Fixture","ref":"Case 001"}]}]}


class RenderTests(unittest.TestCase):
    def test_unknown_suppressed_zero_retained(self):
        data=brief()
        data["chapters"][0]["metrics"][0]["value"]=0
        clean=render.validate(data)
        self.assertEqual([r["value"] for r in clean["chapters"][0]["metrics"]],[0])
        self.assertEqual(len(data["chapters"][0]["metrics"]),2)

    def test_invalid_metric_dates_or_unsafe_label(self):
        for value in (True,float("nan"),float("inf"),-1):
            data=brief()
            data["chapters"][0]["metrics"][0]["value"]=value
            with self.assertRaises(ValueError):
                render.validate(data)
        for change in ({"coverage":""}, {"window_end":"2026-11-01"}):
            data=brief()
            data.update(change)
            with self.assertRaises(ValueError):
                render.validate(data)
        data=brief()
        data["chapters"][0]["sources"][0]["ref"]="https://example.invalid/incident"
        with self.assertRaises(ValueError):
            render.validate(data)

    def test_cues_preserve_information(self):
        s="The patch passed. The workspace retained version 1.2.3. " + ("A longer observation was privately verified, " * 4).strip()
        self.assertEqual(" ".join(render.split_cues(s)),s)
        self.assertEqual(render.timestamp(62.187),"00:01:02,187")
        self.assertEqual(render.timestamp(0.9998),"00:00:01,000")

    def test_motion_and_child_views(self):
        first=brief()
        chapter=first["chapters"][0]
        chapter.pop("metrics")
        chapter["timeline"]=[{"label":"Review","detail":"Case desk checked source."},{"label":"Next owner","detail":"Maintainer verifies deployment."}]
        data=render.validate(first)
        a=render.paint(data,0,0,10,"",0)
        b=render.paint(data,0,9,10,"Deployment is unknown.",.9)
        self.assertEqual(a.size,(1280,720))
        self.assertNotEqual(a.getpixel((85,294)), b.getpixel((85,294)))
        case=copy.deepcopy(first)
        case["chapters"][0].pop("timeline")
        case["chapters"][0]["bullets"]=["Maintainer owns recovery."]
        self.assertEqual(render.paint(render.validate(case),0,1,4,"",.3).size,(1280,720))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg and FFprobe required")
    def test_container_and_timing(self):
        with tempfile.TemporaryDirectory() as temporary:
            p=Path(temporary)
            film=p/"report.mp4"
            srt=p/"report.srt"
            result=render.render(brief(),film,srt,"off")
            self.assertEqual(result["voice"],"off")
            probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_chapters","-show_format",
                                                       "-of","json",str(film)]))
            video=next(s for s in probe["streams"] if s["codec_type"]=="video")
            self.assertEqual((video["width"],video["height"],video["codec_name"]),(1280,720,"h264"))
            self.assertTrue(any(s["codec_name"]=="mov_text" for s in probe["streams"]))
            self.assertEqual(len(probe["chapters"]),1)
            self.assertAlmostEqual(float(probe["format"]["duration"]),result["duration_seconds"],delta=.12)
            self.assertIn("Deployment is unknown.",srt.read_text())


if __name__=="__main__":
    unittest.main()
