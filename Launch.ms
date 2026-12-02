(
    local directory = getFilenamePath (getSourceFileName())
    python.ExecuteFile (directory + "Launch.py")
)
