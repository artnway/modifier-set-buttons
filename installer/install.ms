(
    local directory = getFilenamePath (getSourceFileName())
    python.ExecuteFile (directory + "installer.py")
)
