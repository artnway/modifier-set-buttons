(
    local code = "import runpy; from pathlib import Path; from pymxs import runtime as rt; " +
        "p = Path(str(rt.getDir(rt.Name('userScripts')))) / 'Artnway' / 'Modifier_Set_Buttons' / 'Launch.py'; " +
        "runpy.run_path(str(p), init_globals={'_startup_modifier_buttons': True}) if p.is_file() else None"
    python.Execute code
)
