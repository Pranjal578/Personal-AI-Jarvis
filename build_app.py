"""
build_app.py
────────────
Automated packaging script for Jarvis Personal AI Companion using PyInstaller.
It compiles the desktop orb as a windowed application, builds the main backend,
bundles all NiceGUI assets, and maps them into a standalone output directory.
"""

import os
import sys
import subprocess
import shutil

def check_pyinstaller():
    """Ensure PyInstaller is installed in the active environment."""
    try:
        import PyInstaller
        print("PyInstaller is installed")
    except ImportError:
        print("Installing PyInstaller inside the active virtual environment...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])


def build_orb():
    """Build the standalone windowed desktop orb executable."""
    print("=========================================")
    print(" Building ui/orb.py -> orb.exe...       ")
    print("=========================================")
    
    # We build orb with --noconsole (no console window pop-up)
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconsole",
        "--clean",
        "--name=orb",
        "--distpath=dist/orb_build",
        "--workpath=build/orb_build",
        "ui/orb.py"
    ]
    subprocess.check_call(cmd)
    
    # Locate the generated orb.exe
    src_orb = os.path.join("dist", "orb_build", "orb", "orb.exe")
    if not os.path.exists(src_orb):
        # Fallback if PyInstaller built a single file instead of folder
        src_orb = os.path.join("dist", "orb_build", "orb.exe")
        
    if os.path.exists(src_orb):
        print(f"Standalone orb compiled at {src_orb}")
        return src_orb
    else:
        raise FileNotFoundError("Could not find compiled orb.exe")


def build_main(orb_exe_path):
    """Build the main Jarvis backend, bundling NiceGUI assets and the compiled orb.exe."""
    print("=========================================")
    print(" Building main.py -> Jarvis.exe...       ")
    print("=========================================")
    
    # Find nicegui package path dynamically to bundle its assets
    import nicegui
    nicegui_dir = os.path.dirname(nicegui.__file__)
    print(f"Bundling NiceGUI assets from: {nicegui_dir}")
    
    # Define data files to bundle
    # NiceGUI needs its assets bundled as "nicegui" in the root of the output
    add_data_nicegui = f"{nicegui_dir}{os.pathsep}nicegui"
    
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--clean",
        "--name=Jarvis",
        "--distpath=dist",
        "--workpath=build/main_build",
        f"--add-data={add_data_nicegui}",
        # Bundle the compiled orb.exe directly in the root of the executable directory
        f"--add-data={orb_exe_path}{os.pathsep}.",
        # Include env file placeholder
        f"--add-data=.env{os.pathsep}.",
        "main.py"
    ]
    subprocess.check_call(cmd)
    print("Jarvis backend compiled successfully at dist/Jarvis/Jarvis.exe")


def main():
    # Make sure we're in the workspace root
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    
    check_pyinstaller()
    
    # Clean up previous builds to avoid caching issues
    for folder in ["build", "dist"]:
        if os.path.exists(folder):
            print(f"Cleaning previous '{folder}' folder...")
            shutil.rmtree(folder, ignore_errors=True)
            
    try:
        orb_path = build_orb()
        build_main(orb_path)
        
        # Post-build: copy data folder structure if needed
        os.makedirs(os.path.join("dist", "Jarvis", "data"), exist_ok=True)
        print("\n=========================================")
        print(" BUILD COMPLETED SUCCESSFULLY!           ")
        print(" Output is located in: dist/Jarvis/     ")
        print(" Run Jarvis using: dist/Jarvis/Jarvis.exe")
        print("=========================================")
    except Exception as e:
        print(f"Build failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
