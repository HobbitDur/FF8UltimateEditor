"""
Ifrit CLI Tool (monster .dat — non-AI parts; AI has its own 'ifrit-ai' tool).

Headless monster editing, same operations as the Ifrit GUI tabs:
  • export-xlsx    (c0m .dat file(s) → one Excel workbook, Stat/StatExcel tab data)
  • import-xlsx    (Excel workbook → the matching c0m .dat files, in place)
  • export-gltf    (c0m .dat → .glb: mesh, textures, skeleton, every animation)
  • import-gltf    (.glb mesh → back into a c0m .dat; other sections preserved)
  • export-seq-xml (section 5 animation sequences → XML)
  • import-seq-xml (XML → section 5 of a c0m .dat)
  • export-sections (.dat → one folder with one file per section)
  • apply-sections  (section folder → onto a base .dat, sections without a file are kept)
  • convert-fps     (.dat files → 30 fps for FFNx True30FPS: animations 2n frames, sequences,
                     camera durations x2; or 60 fps: animation frames only; --ffnx-chunks: only the
                     changed sections of c0m000-143, dXc and dXw, as FFNx section chunks)
"""

import argparse
import pathlib
import re
import sys

from .base import BaseCliTool
from .common import PROJECT_ROOT


class _Holder:
    """Minimal stand-in for IfritManager so GltfExporter can read the model. The exporter
    decodes the textures itself from the model's texture section (Qt-free, the same images
    as the GUI export), so no texture list is needed here."""

    def __init__(self, enemy):
        self.enemy = enemy


def _load_enemy(dat_path: str):
    """Headless monster load (no QApplication)."""
    from FF8GameData.gamedata import GameData
    from FF8GameData.dat.monsteranalyser import MonsterAnalyser
    from Ifrit.IfritAI.AICompiler.AIDecompiler import AIDecompiler

    game_data = GameData(str(PROJECT_ROOT / "FF8GameData"))
    game_data.load_all()
    decompiler = AIDecompiler(game_data, [], None)
    enemy = MonsterAnalyser(game_data)
    enemy.load_file_data(dat_path, game_data)
    enemy.analyse_loaded_data(game_data, decompiler)
    return game_data, enemy


def _collect_dat_files(inputs) -> list:
    """Expand --input values: each may be a c0mNNN.dat file or a folder of them (scanned by the
    shared list_monster_files, which keeps only canonical c0mNNN.dat names - the xlsx manager
    derives the monster id from the filename and chokes on anything else)."""
    from FF8GameData.dat.sectionfiles import list_monster_files
    files = []
    for value in inputs:
        path = pathlib.Path(value)
        if path.is_dir():
            files.extend(str(dat) for dat in list_monster_files(path))
        else:
            files.append(str(path))
    if not files:
        raise ValueError("No .dat file found in the given input(s)")
    return files


def _ifrit_manager():
    from Ifrit.ifritmanager import IfritManager
    return IfritManager(game_data_folder=str(PROJECT_ROOT / "FF8GameData"))


def _cmd_export_xlsx(args) -> int:
    manager = _ifrit_manager()
    files = _collect_dat_files(args.input)
    manager.create_xlsx_file(args.output)
    manager.dat_to_xlsx(files, analyse_ai=args.ai)
    print(f"[ok] {len(files)} .dat file(s) exported to {args.output} "
          "(files that are not monsters skipped)")
    return 0


def _cmd_import_xlsx(args) -> int:
    from Ifrit.IfritXlsx import xlsxmanager
    manager = _ifrit_manager()
    files = _collect_dat_files([args.dat_dir])
    manager.load_xlsx_file(args.xlsx)
    if args.monster_ids:
        monster_ids = tuple(args.monster_ids)
    else:
        monster_ids = tuple(
            int(re.search(r"\d+", sheet.title).group())
            for sheet in manager._xlsx_to_dat_manager.workbook
            if sheet.title != xlsxmanager.REF_DATA_SHEET_TITLE)
    manager.xlsx_to_dat(files, monster_ids)
    manager.close_xlsx_file()
    print(f"[ok] Monsters {sorted(monster_ids)} imported from {args.xlsx} into {args.dat_dir} (in place)")
    return 0


def _cmd_export_gltf(args) -> int:
    from Ifrit.Ifrit3D.gltfexporter import GltfExporter
    _, enemy = _load_enemy(args.input)
    exporter = GltfExporter(_Holder(enemy))
    nb_texture = len(exporter._texture_images())
    exporter.export(args.output)
    textures = f"{nb_texture} texture(s)" if nb_texture else "no texture found, flat material"
    print(f"[ok] {args.input} exported to {args.output} (mesh, {textures}, skeleton, animations)")
    return 0


def _cmd_import_gltf(args) -> int:
    from Ifrit.Ifrit3D.gltfimporter import GltfImporter
    game_data, enemy = _load_enemy(args.input)
    stats = GltfImporter().import_into_enemy(args.glb, enemy)
    enemy.write_data_to_file(game_data, args.output)
    print(f"[ok] Mesh imported ({stats['vertices']} vertices, {stats['triangles']} triangles, "
          f"{stats['bones_used']} bones), written to {args.output}")
    return 0


def _cmd_export_seq_xml(args) -> int:
    from FF8GameData.dat.sectionfiles import animseqfile
    _, enemy = _load_enemy(args.input)
    animseqfile.write_seq_animation_data(enemy.seq_animation_data['seq_animation_data'], args.output)
    nb = len(enemy.seq_animation_data['seq_animation_data'])
    print(f"[ok] {nb} animation sequences exported to {args.output}")
    return 0


def _cmd_import_seq_xml(args) -> int:
    from FF8GameData.dat.sectionfiles import animseqfile
    game_data, enemy = _load_enemy(args.input)
    seq_data = animseqfile.read_seq_animation_data(args.xml)
    if not seq_data:
        print(f"[error] No animation sequences found in {args.xml}", file=sys.stderr)
        return 1
    enemy.seq_animation_data['seq_animation_data'] = seq_data
    enemy.write_data_to_file(game_data, args.output)
    print(f"[ok] {len(seq_data)} animation sequences imported, written to {args.output}")
    return 0


def _section_names(value):
    from FF8GameData.dat.sectionfiles import parse_section_names
    return parse_section_names(value)


def _cmd_export_sections(args) -> int:
    from FF8GameData.dat.sectionfiles import SectionTools, export_sections, folder_name_for
    game_data, enemy = _load_enemy(args.input)
    reference_enemy = None
    if args.only_changed_from:
        _, reference_enemy = _load_enemy(args.only_changed_from)
    folder = pathlib.Path(args.output) / folder_name_for(args.input)
    written = export_sections(enemy, folder, SectionTools(game_data), _section_names(args.sections), reference_enemy)
    print(f"[ok] {len(written)} section file(s) written to {folder}: {', '.join(written)}")
    return 0


def _cmd_apply_sections(args) -> int:
    from FF8GameData.dat.sectionfiles import SectionTools, apply_sections
    game_data, enemy = _load_enemy(args.input)
    applied = apply_sections(enemy, args.folder, SectionTools(game_data), _section_names(args.sections))
    enemy.write_data_to_file(game_data, args.output)
    print(f"[ok] {len(applied)} section file(s) applied ({', '.join(applied)}), written to {args.output}")
    return 0


def _cmd_convert_fps(args) -> int:
    """Ifrit's "Convert files to 30/60 FPS": at 30 fps the real FFNx True30FPS conversion (2n-frame
    animations, rewritten sequences, camera durations x2, a character family whole or not at all)."""
    import os
    import shutil
    from Ifrit.ifritmanager import IfritManager
    paths = []
    for path in args.input:
        path = pathlib.Path(path)
        paths.extend(sorted(p for p in path.iterdir() if IfritManager.is_battle_model_file(p.name))
                     if path.is_dir() else [path])
    if args.ffnx_chunks and not args.output_dir:
        print("[error] --ffnx-chunks needs --output-dir (the files FFNx can't take as chunks go there)")
        return 1
    sources = list(paths)
    if args.output_dir:
        os.makedirs(args.output_dir, exist_ok=True)
        copies = []
        for path in paths:
            copy = pathlib.Path(args.output_dir) / path.name
            shutil.copyfile(path, copy)
            copies.append(copy)
        paths = copies
    manager = IfritManager(str(PROJECT_ROOT / "FF8GameData"))
    reports = manager.convert_file_list_to_fps([str(p) for p in paths], args.fps,
                                               split_when_too_long=not args.no_split)
    failed = 0
    for report in reports:
        name = report['file'] + (f" ({report['name']})" if report['name'] else "")
        if report['error'] or report['skipped_list']:
            failed += 1
            reason = report['error'] or "; ".join(
                f"{'camera' if anim_id == 'camera' else f'animation {anim_id}'}: {why}"
                for anim_id, why in report['skipped_list'])
            print(f"[not converted] {name}: {reason}")
            continue
        detail = f"{report['nb_converted']} animation(s)"
        sequence_report = report.get('sequence_report')
        if sequence_report is not None:
            count = sequence_report.count()
            detail += (f", sequences {count.get('rewritten', 0)} rewritten / {count.get('unchanged', 0)} unchanged"
                       + (f" / {count.get('fallback', 0)} at 15 Hz cadence" if count.get('fallback') else "")
                       + (f" / {count.get('manual', 0) + count.get('refused', 0)} MANUAL"
                          if count.get('manual') or count.get('refused') else ""))
        if report.get('camera_report') is not None:
            detail += f", camera {report['camera_report'].summary()}"
        grip = report.get('grip_report')
        if grip and grip['grip'] is not None and grip.get('steady', True):
            detail += (f", grip kept in the hand on {grip['nb_pinned']} in-between(s)"
                       f" (worst {grip['worst_before']:.2f} -> {grip['worst_after']:.2f})")
        elif grip and grip['grip'] is not None:
            detail += f", no steady grip in the hand (spread {grip['grip'].spread:.2f}): left as blended"
        print(f"[ok] {name}: {detail}")
        for warning in report.get('warning_list', []):
            print(f"    [warning] {warning}")
    if args.ffnx_chunks:
        _split_into_ffnx_chunks(sources, paths, pathlib.Path(args.ffnx_chunks))
    return 1 if failed else 0


def _split_into_ffnx_chunks(sources, copies, chunk_folder):
    """Each converted copy: removed if it is still its source, else replaced by FFNx chunks of the
    sections that changed when FFNx accepts chunks for it (c0m000-143, dXc, dXw) and the chunks rebuild
    it exactly, else kept whole."""
    from FF8GameData.dat.ffnxchunks import accepts_chunks, rebuild, write_chunks
    unchanged = chunked = whole = 0
    for source, copy in zip(sources, copies):
        reference, converted = source.read_bytes(), copy.read_bytes()
        if converted == reference:
            copy.unlink()
            unchanged += 1
        elif accepts_chunks(copy.name, reference) and accepts_chunks(copy.name, converted):
            written = write_chunks(copy.name, reference, converted, chunk_folder)
            if rebuild(reference, chunk_folder, copy.name) != converted:
                for chunk in chunk_folder.glob(f"{copy.name}.chunk.*"):
                    chunk.unlink()
                whole += 1
                print(f"[whole] {copy.name}: its chunks would not rebuild it exactly, kept whole")
                continue
            copy.unlink()
            chunked += 1
            print(f"[chunks] {copy.name}: section(s) {', '.join(map(str, written))}")
        else:
            whole += 1
    print(f"[ok] FFNx chunks: {chunked} file(s) as chunks in {chunk_folder}, {whole} kept whole, "
          f"{unchanged} unchanged (not written)")


class IfritModelCliTool(BaseCliTool):
    """CLI tool for monster .dat model/stat/seq editing (AI lives in 'ifrit-ai')."""

    @property
    def name(self) -> str:
        return "ifrit"

    @property
    def description(self) -> str:
        return "Monster editor: xlsx stats export/import, glTF mesh export/import, seq XML, section folders"

    def build_parser(self) -> argparse.ArgumentParser:
        parser = argparse.ArgumentParser(
            prog="ff8-cli ifrit",
            description="Headless monster .dat editor (same operations as the Ifrit GUI tabs; "
                        "AI editing is in the separate 'ifrit-ai' tool)",
        )
        sub = parser.add_subparsers(dest="command", required=True)

        p_xlsx_out = sub.add_parser("export-xlsx", help="Export monster stats to an Excel workbook")
        p_xlsx_out.add_argument("--input", "-i", nargs="+", required=True,
                                help="c0mNNN.dat file(s) and/or a folder containing them")
        p_xlsx_out.add_argument("--output", "-o", required=True, help="Output .xlsx path")
        p_xlsx_out.add_argument("--ai", action="store_true", help="Also dump the AI code in each sheet")
        p_xlsx_out.set_defaults(func=_cmd_export_xlsx)

        p_xlsx_in = sub.add_parser("import-xlsx", help="Apply an Excel workbook onto the c0m .dat files (in place)")
        p_xlsx_in.add_argument("--xlsx", "-x", required=True, help="Workbook produced by export-xlsx")
        p_xlsx_in.add_argument("--dat-dir", "-d", required=True, help="Folder containing the c0mNNN.dat files")
        p_xlsx_in.add_argument("--monster-ids", type=int, nargs="+",
                               help="Only these monster ids (default: every sheet in the workbook)")
        p_xlsx_in.set_defaults(func=_cmd_import_xlsx)

        p_gltf_out = sub.add_parser("export-gltf", help="Export a monster to .glb (mesh/textures/skeleton/animations)")
        p_gltf_out.add_argument("--input", "-i", required=True, help="Path to the c0mNNN.dat")
        p_gltf_out.add_argument("--output", "-o", required=True, help="Output .glb path")
        p_gltf_out.set_defaults(func=_cmd_export_gltf)

        p_gltf_in = sub.add_parser("import-gltf", help="Import a .glb mesh back into a c0m .dat")
        p_gltf_in.add_argument("--input", "-i", required=True, help="Path to the base c0mNNN.dat")
        p_gltf_in.add_argument("--glb", "-g", required=True, help=".glb previously exported (mesh may be edited)")
        p_gltf_in.add_argument("--output", "-o", required=True, help="Path of the .dat to write (can equal --input)")
        p_gltf_in.set_defaults(func=_cmd_import_gltf)

        p_seq_out = sub.add_parser("export-seq-xml", help="Export the section-5 animation sequences to XML")
        p_seq_out.add_argument("--input", "-i", required=True, help="Path to the c0mNNN.dat")
        p_seq_out.add_argument("--output", "-o", required=True, help="Output .xml path")
        p_seq_out.set_defaults(func=_cmd_export_seq_xml)

        p_seq_in = sub.add_parser("import-seq-xml", help="Import an animation-sequence XML into a c0m .dat")
        p_seq_in.add_argument("--input", "-i", required=True, help="Path to the base c0mNNN.dat")
        p_seq_in.add_argument("--xml", "-x", required=True, help="XML produced by export-seq-xml")
        p_seq_in.add_argument("--output", "-o", required=True, help="Path of the .dat to write (can equal --input)")
        p_seq_in.set_defaults(func=_cmd_import_seq_xml)

        from FF8GameData.dat.sectionfiles import SECTION_FILE_NAMES
        sections_help = f"Comma separated section files to use (default: all). Names: {', '.join(SECTION_FILE_NAMES)}"

        p_sections_out = sub.add_parser("export-sections",
                                        help="Export every section of a .dat as its own file, into <output>/<dat name>/")
        p_sections_out.add_argument("--input", "-i", required=True, help="Path to the .dat")
        p_sections_out.add_argument("--output", "-o", required=True, help="Folder receiving the <dat name> section folder")
        p_sections_out.add_argument("--sections", help=sections_help)
        p_sections_out.add_argument("--only-changed-from",
                                    help="A reference .dat (typically vanilla): only write the sections that differ from it")
        p_sections_out.set_defaults(func=_cmd_export_sections)

        p_sections_in = sub.add_parser("apply-sections",
                                       help="Apply a section folder onto a .dat (sections without a file are kept)")
        p_sections_in.add_argument("--input", "-i", required=True, help="Path to the base .dat (e.g. vanilla)")
        p_sections_in.add_argument("--folder", "-f", required=True, help="Section folder (e.g. sections/c0m071)")
        p_sections_in.add_argument("--output", "-o", required=True, help="Path of the .dat to write (can equal --input)")
        p_sections_in.add_argument("--sections", help=sections_help)
        p_sections_in.set_defaults(func=_cmd_apply_sections)

        p_fps = sub.add_parser(
            "convert-fps",
            help="Convert battle model .dat files to 30 fps (FFNx True30FPS: animations 2n frames, sequences, "
                 "camera) or 60 fps (animation frames only); a character family whole or not at all")
        p_fps.add_argument("--input", "-i", nargs="+", required=True,
                           help="c0m/dXc/dXw .dat file(s) and/or folders (give a character's body AND weapons)")
        p_fps.add_argument("--fps", type=int, choices=(30, 60), default=30, help="Target rate (default 30)")
        p_fps.add_argument("--output-dir", "-o", help="Convert copies written there (omitted: in place)")
        p_fps.add_argument("--no-split", action="store_true", help="Refuse a file instead of splitting a too-long animation")
        p_fps.add_argument("--ffnx-chunks",
                           help="Folder for FFNx section chunks (<name>.chunk.N, game path direct/battle/): a converted "
                                "c0m000-143, dXc or dXw is written there as its changed sections only (dXc/dXw need "
                                "an FFNx newer than 1.25.2); the others stay whole in --output-dir; a file the "
                                "conversion left as it was is not written")
        p_fps.set_defaults(func=_cmd_convert_fps)

        return parser

    def execute(self, args: argparse.Namespace) -> int:
        try:
            return args.func(args)
        except Exception as e:
            print(f"[error] {e}", file=sys.stderr)
            return 1
