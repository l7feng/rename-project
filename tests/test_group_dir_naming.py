"""批量分组改名的集目录命名回归。

2026-11-27（35-太阳神 FinalMix 理想模板）覆盖三处修正：
1. 集目录前缀与 Master 文件名同构 —— 集数两位补零（`1集` → `01集`）；
2. FinalMix / Project / Stem 这类固定容器目录不被当成集目录改名；
3. `太阳神 01集 STEM`（分类已并进目录名）不再被改成丢后缀或套 `STEM\\`。

2026-12-01 用户改口（参照 D:\\共享文件夹\\交付）：**文件夹要和 Master 同名**，
`STEM` / `STME` 这类轨道信息不得出现在文件夹名上 —— 新的打包文件夹不再拼分类
后缀，旧 `… STEM` 目录改名时也去掉后缀，文件平铺进 Master 同名文件夹。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/rename-project/code"))
import core_rules as c


class GroupDirNaming(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write(self, rel, data=b"\0"):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return str(p)

    def plan(self, root, ep_tpl="{片名} {集数}集", **kw):
        paths = c.scan_dir(str(root), recursive=True)
        items, _stats = c.make_plan(
            paths, "{片名} {集数}集 {日期} {版本}", c.DEFAULT_RULES, {},
            targets=c.DEFAULT_TARGETS, root=str(root), date_from_mtime=False,
            rename_files=kw.get("rename_files", True),
            rename_ep_dirs=kw.get("rename_ep_dirs", True),
            ep_dir_template=ep_tpl,
            group_master=kw.get("group_master", True),
            rename_subtracks=kw.get("rename_subtracks", True),
            keep_in_place=kw.get("keep_in_place", False))
        return items

    def test_group_dir_prefix_matches_master_zero_padding(self):
        src = self.write("太阳神 01集 1123 V03.wav")
        items = self.plan(self.root)
        self.assertEqual(Path(items[0].dst).parent.name, "太阳神 01集")
        self.assertEqual(Path(items[0].dst).name, "太阳神 01集 1123 V03.wav")

    def test_container_dir_never_renamed_when_root_is_project(self):
        project = self.root / "35-太阳神D_261126_7F"
        src = self.write("35-太阳神D_261126_7F/FinalMix/太阳神 01集 1123 V03.wav")
        items = self.plan(project)
        dst = Path(items[0].dst)
        self.assertEqual(dst.parent, project / "FinalMix" / "太阳神 01集")
        self.assertTrue((project / "FinalMix").is_dir())
        self.assertEqual(Path(src).parent, project / "FinalMix")

    def test_legacy_stem_folder_converges_to_master_name(self):
        """旧 `太阳神 01集 STEM`：改名只保留 Master 格式，不再带 STEM 后缀。"""
        self.write("FinalMix/太阳神 01集 STEM/太阳神 01_D&F.wav")
        items = self.plan(self.root / "FinalMix")
        self.assertEqual(len(items), 1)
        dst = Path(items[0].dst)
        self.assertEqual(dst.parent, self.root / "FinalMix" / "太阳神 01集")
        self.assertEqual(dst.name, "太阳神 01_D&F.wav")

    def test_group_folder_has_no_category_suffix(self):
        src = self.write("1 STEM/太阳神 01_D&F.wav")
        items = self.plan(self.root)
        dst = Path(items[0].dst)
        self.assertEqual(dst.parent.name, "太阳神 01集")
        self.assertEqual(dst.parent.parent, self.root)

    def test_group_folder_matches_master_name(self):
        """打包文件夹与 Master 同名：带日期/版本，且不出现任何分类后缀。"""
        self.write("太阳神 09集 1130 V04.wav")
        self.write("太阳神 09集 1130 V04_D&F.wav")
        self.write("太阳神 09集 1130 V04_DX-BUS-Master.wav")
        items = self.plan(self.root, ep_tpl="{片名} {集数}集 {日期} {版本}")
        self.assertTrue(items)
        parents = {Path(i.dst).parent.name for i in items if i.status == ""}
        self.assertEqual(parents, {"太阳神 09集 1130 V04"})
        self.assertFalse(any("STEM" in p for p in parents))

    def test_numeric_group_dir_has_no_category_subdir(self):
        self.write("23/太阳神 23_D&F.wav")
        items = self.plan(self.root, ep_tpl="{集数}")
        dst = Path(items[0].dst)
        self.assertEqual(dst.parent, self.root / "23")
        self.assertEqual(dst.name, "太阳神 23_D&F.wav")

    def test_category_dir_selected_as_root_groups_flat_tracks(self):
        """2026-11-27 用户报障：直接把 `…\\Stem` 选成目标目录时，Stem 是分类目录，
        旧逻辑会把它剥到父级，全部变成“已是目标命名”、执行按钮点不动。"""
        stem = self.root / "Stem"
        self.write("Stem/太阳神 11集_D&F.wav")
        self.write("Stem/太阳神 11集_MX-BUS-Master.wav")
        items = self.plan(stem, ep_tpl="{片名} {集数}集", rename_subtracks=True)
        self.assertTrue(all(i.status == "" for i in items))
        dst = Path(items[0].dst)
        self.assertEqual(dst.parent.parent, stem)
        self.assertEqual(dst.parent.name, "太阳神 11集")
        self.assertEqual(dst.name, "太阳神 11_D&F.wav")

    def test_category_root_keeps_names_when_subtrack_rename_off(self):
        stem = self.root / "Stem"
        src = self.write("Stem/太阳神 12集_D&F.wav")
        items = self.plan(stem, ep_tpl="{片名} {集数}集",
                          rename_subtracks=False)
        self.assertEqual(items[0].status, "")
        self.assertEqual(Path(items[0].dst).parent.name, "太阳神 12集")
        self.assertEqual(Path(items[0].dst).name, "太阳神 12集_D&F.wav")

    def test_manual_replan_matches_auto_dir(self):
        """人工分类重算必须和自动计划落到同一个 Master 同名目录，不能两套风格。"""
        stem = self.root / "Stem"
        src = self.write("Stem/太阳神 11集_D&F.wav")
        auto = self.plan(stem, ep_tpl="{片名} {集数}集")[0]
        manual = c.manual_plan_item(
            src, "11", "STEM", "D&F", "{片名} {集数}集 {日期} {版本}",
            {"片名": "太阳神"}, root=str(stem), targets=c.DEFAULT_TARGETS,
            rename_ep_dirs=True, rename_files=True,
            ep_dir_template="{片名} {集数}集",
            group_master=False, rename_subtracks=True)
        self.assertEqual(manual.dst, auto.dst)

    def test_parent_root_keeps_category_subfolder(self):
        """root 选成共享文件夹时，Stem 这类一级分类目录要留在原地，不能把文件拉到 root。"""
        stem = self.root / "Stem"
        self.write("Stem/太阳神 11集_D&F.wav")
        items = self.plan(self.root, ep_tpl="{片名} {集数}集")
        dst = Path(items[0].dst)
        self.assertEqual(dst.parent.parent, stem)
        self.assertEqual(dst.parent.name, "太阳神 11集")

    def test_empty_group_format_follows_file_format(self):
        """分组文件夹格式留空 = 跟随文件名格式（与 Master 同名）。"""
        self.write("太阳神 09集 1130 V04.wav")
        items = self.plan(self.root, ep_tpl="")
        self.assertEqual(Path(items[0].dst).parent.name, "太阳神 09集 1130 V04")
        items = self.plan(self.root, ep_tpl="跟随文件名格式")
        self.assertEqual(Path(items[0].dst).parent.name, "太阳神 09集 1130 V04")

    def test_prefix_template_strips_track_info(self):
        self.assertEqual(
            c.prefix_template_from_file_template("{片名} {集数}集 {日期} {版本}_{轨道信息}"),
            "{片名} {集数}集 {日期} {版本}")
        self.assertEqual(
            c.prefix_template_from_file_template("{片名} {集数}_{轨道信息}"),
            "{片名} {集数}")
        self.assertEqual(
            c.prefix_template_from_file_template("{片名} {集数}集 {日期} {版本}"),
            "{片名} {集数}集 {日期} {版本}")

    def test_keep_in_place_never_builds_stem_subdir(self):
        """「只改名、全部留在原目录」：Master 与分轨都不得进入 STEM/BUS 子目录。"""
        master = self.write("黑帮千金 01集 1127 V01.wav")
        stem = self.write("Stem/太阳神 11集_D&F.wav")
        items = self.plan(self.root, keep_in_place=True, group_master=True)
        by_src = {os.path.abspath(i.src): i for i in items}
        self.assertEqual(Path(by_src[master].dst).parent,
                         Path(master).parent)
        self.assertEqual(Path(by_src[stem].dst).parent,
                         Path(stem).parent)
        self.assertEqual(Path(by_src[stem].dst).name, "太阳神 11_D&F.wav")


if __name__ == "__main__":
    unittest.main()
