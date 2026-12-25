#!/bin/sh
# Recompile Lecture.java et affiche la valeur LECTURE_DEX à coller dans telecommande-tv.py.
# Il faut Java 17, r8.jar (dl.google.com, com.android.tools:r8) et android-all.jar (Maven, org.robolectric:android-all 11).
set -e
cd "$(dirname "$0")"; t=$(mktemp -d)
javac --release 8 -cp "${ANDROID_ALL:-android-all.jar}" -d "$t" Lecture.java
java -cp "${R8:-r8.jar}" com.android.tools.r8.D8 --release --min-api 28 --lib "${ANDROID_ALL:-android-all.jar}" --output "$t" "$t"/*.class
base64 -w0 "$t/classes.dex"; echo
