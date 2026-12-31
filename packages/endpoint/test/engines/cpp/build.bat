@echo off
rem Builds the test game, the odd input test and the Unreal layer with MSVC into the folder "build" beside this file.
rem With g++: g++ -std=c++17 -I../../../cpp hop.cpp taketurn.cpp -o hop   (and -lws2_32 on Windows, -pthread on Linux)
call "C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools\VC\Auxiliary\Build\vcvars64.bat" >nul
cd /d "%~dp0"
if not exist build mkdir build
set flags=/nologo /std:c++17 /W4 /WX /permissive- /O2 /I..\..\..\cpp
cl %flags% /EHsc hop.cpp taketurn.cpp /Fobuild\ /Febuild\hop.exe || exit /b 1
cl %flags% /EHsc odd.cpp /Fobuild\ /Febuild\odd.exe || exit /b 1

rem As Unreal does it: no exceptions, no RTTI, more warnings, C++20, and its macros. The engine is a stand-in.
for %%d in (Blueprint Engine GameFramework HAL Kismet Misc Subsystems UObject Widgets Windows) do if not exist build\ue\%%d mkdir build\ue\%%d
for %%f in (CoreMinimal InputCoreTypes Tickable GeneralProjectSettings TakeTurnSubsystem.generated Blueprint\BlueprintExceptionInfo Engine\Engine
 Engine\GameInstance Engine\GameViewportClient Engine\World GameFramework\PlayerController GameFramework\PlayerInput HAL\IConsoleManager Kismet\GameplayStatics
 Misc\App Misc\CommandLine Misc\CoreDelegates Misc\EngineVersionComparison Subsystems\GameInstanceSubsystem UObject\Script UObject\Stack Widgets\SWindow
) do echo #include "unreal_stub.h"> build\ue\%%f.h
echo #pragma push_macro("TEXT")> build\ue\Windows\AllowWindowsPlatformTypes.h
echo #undef TEXT>> build\ue\Windows\AllowWindowsPlatformTypes.h
echo #pragma pop_macro("TEXT")> build\ue\Windows\HideWindowsPlatformTypes.h
set bare=/nologo /std:c++20 /W4 /WX /permissive- /O2 /I..\..\..\cpp /DUNICODE /D_UNICODE /EHs-c- /GR- /D_HAS_EXCEPTIONS=0 /we4456 /we4458 /we4459 /we4668 /wd4100 /wd4201 /I. /Ibuild\ue /I..\..\..\unreal /c /Fobuild\
cl %flags% /EHs-c- /GR- /D_HAS_EXCEPTIONS=0 /c taketurn.cpp /Fobuild\bare.obj || exit /b 1
cl %bare% /DSTUB_MINOR=4 ..\..\..\unreal\TakeTurnSubsystem.cpp unreal_use.cpp || exit /b 1
cl %bare% /DSTUB_MINOR=6 ..\..\..\unreal\TakeTurnSubsystem.cpp unreal_use.cpp || exit /b 1
build\odd.exe
