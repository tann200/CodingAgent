---
name: java-checks
description: Build a Maven or Gradle Java project and run one test class or method here.
---

# java-checks

## Build

Maven: `mvn -q test-compile`; Gradle: `gradle testClasses`. Prefer the wrapper
the project carries — `./mvnw` or `./gradlew` on Linux, `mvnw.cmd` or
`gradlew.bat` on Windows — over the installed program: it is the version the
project itself chose.

## Run one test

Maven: `mvn test -Dtest=<Class>#<method>` runs one method, or `-Dtest=<Class>`
for one class. Gradle: `gradle test --tests <Class>.<method>` runs one method,
or `--tests <Class>` for one class. The wrapper comes first when the project
has it. A class is named as the build tool names it: the fully qualified name
when the project has packages.

## Selenide

A project that depends on Selenide is a Java UI-test project; the same commands
run its tests. A test that needs a browser or a grid names that environment.

## Allure 3

With Allure 3 in the project, run through `allure agent -- <command>` so the
local run keeps the full record of Allure.

## What is not the fault of the code

No network and no browser are not a failure of the code. A project that is part
of a larger one is read on its own: its build file decides, not the repository
above it.
