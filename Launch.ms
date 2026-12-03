(
    local path = (getFilenamePath (getSourceFileName())) + "Launch.py"
    local pythonPath = substituteString path "\\" "/"
    python.Execute ("import runpy; runpy.run_path(\"" + pythonPath + "\")")
)
