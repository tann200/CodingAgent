---
name: dotnet-checks
description: Build a C# project, run one test, read compiler errors.
---

# dotnet-checks

## Build

Run `dotnet build <file.sln or file.csproj> --nologo -v q`. Name the file: a folder
with both kinds of file is refused (`MSB1050`). The first build may download
NuGet packages; a failure without network usually means the packages could
not be restored. The check allows 300 seconds for that.

## Run tests

`dotnet test --nologo -v q --filter "FullyQualifiedName~<name>"` runs one
test class or one method. Prefer the filter to editing test code.

## Read compiler errors

- `CS0246`: a type or namespace was not found; check the `using` directives.
- `CS0103`: a name does not exist in this scope.
- `CS1061`: a member is missing on the type; check the project reference.
- `NU1301`: no network. `NU1101`: no package has this name; check the spelling.

## Projects

A solution file (`*.sln`) builds every project in it. When you changed one
project, build that `.csproj` directly with `dotnet build <file.csproj>`.
