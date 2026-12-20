"""Electron sources and assets must participate in candidate drift detection."""
import importlib.util
from pathlib import Path


def test_desktop_build_inputs_are_pinned_without_node_modules():
    root=Path(__file__).parents[2]
    spec=importlib.util.spec_from_file_location('desktop_release_identity',root/'backend/packaging/release_identity.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    files={row['path'] for row in module.source_state(root)['files']}
    for name in ['src/main.mjs','src/preload.cjs','ui/renderer.js','ui/styles.css','ui/index.html','ui/jev.ico','scripts/package.mjs','package.json','package-lock.json']:
        assert 'launcher/Jev.Desktop/'+name in files
    assert 'launcher/Jev.Bootstrap/DesktopProbe.cs' in files
    assert 'launcher/package-electron.ps1' in files
    assert 'scripts/New-JevPortableRelease.ps1' in files
    assert 'scripts/New-JevOnlineRelease.ps1' in files
    assert not any('/node_modules/' in path or '/bin/' in path or '/obj/' in path for path in files)


def test_current_build_entrypoints_only_package_electron():
    root=Path(__file__).parents[2]
    build=(root/'backend/build-windows.ps1').read_text(encoding='utf-8-sig')
    assert '[ValidateSet("Electron")][string]$DesktopShell = "Electron"' in build
    assert "'launcher\\package.ps1'" in build
    assert '-ProductVersion $ProductVersion.Trim()' in build
    assert 'Wpf' not in build and 'wpf-legacy' not in build
    for name in ('build','package'):
        entry=(root/f'launcher/{name}.ps1').read_text(encoding='utf-8-sig')
        assert "'package-electron.ps1'" in entry
        assert '-Bundle $Bundle -ProductVersion $ProductVersion' in entry
        assert 'dotnet' not in entry.lower() and 'wpf' not in entry.lower()
    package=(root/'launcher/package-electron.ps1').read_text(encoding='utf-8-sig')
    assert "'Runtime\\jev-runtime.exe'" in package
    assert "'Jev.Launcher.exe'" in package and "'JEV-DESKTOP.json'" in package
    shortcut=(root/'launcher/JEV.cmd').read_text(encoding='ascii')
    assert 'start ' not in shortcut.lower() and 'exit /b 1' in shortcut


def test_retired_wpf_scripts_require_explicit_historical_gate():
    import shutil, subprocess
    root=Path(__file__).parents[2]
    shell=shutil.which('powershell') or shutil.which('pwsh')
    if not shell:
        import pytest
        pytest.skip('PowerShell is required for legacy refusal test')
    for name,args in [('package',['-Bundle','MISSING-HISTORICAL-BUNDLE']),
                      ('build',['-ControllerReleaseId','historical','-InstalledProfile','historical'])]:
        path=root/f'launcher/{name}-wpf-legacy.ps1'
        text=path.read_text(encoding='utf-8-sig')
        gate='if (-not $HistoricalRollback)'
        assert gate in text and text.index(gate)<text.index('Set-StrictMode')
        result=subprocess.run([shell,'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(path),*args],capture_output=True,timeout=30)
        assert result.returncode!=0
        assert b'WPF' in result.stderr and b'HistoricalRollback' in result.stderr


def test_current_build_rejects_wpf_before_source_resolution():
    import shutil, subprocess
    shell=shutil.which('powershell') or shutil.which('pwsh')
    if not shell:
        import pytest
        pytest.skip('PowerShell is required for parameter binding test')
    root=Path(__file__).parents[2]
    result=subprocess.run([shell,'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(root/'backend/build-windows.ps1'),'-SourceDatabase','MISSING-SOURCE','-DesktopShell','Wpf'],capture_output=True,timeout=30)
    assert result.returncode!=0
    assert b'ParameterArgumentValidationError' in result.stderr and b'DesktopShell' in result.stderr


def test_nx_writeback_sql_and_install_notes_are_pinned():
    root=Path(__file__).parents[2]
    spec=importlib.util.spec_from_file_location('nx_release_identity',root/'backend/packaging/release_identity.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    files={row['path'] for row in module.source_state(root)['files']}
    for name in ('nx_master_writeback.sql','nx_document_writeback.sql','NX-WRITEBACK-README.md'):
        assert 'scripts/sql/'+name in files
