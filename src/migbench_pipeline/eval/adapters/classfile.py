"""Java class-file major-version helpers for the MigrationBench oracle."""

from __future__ import annotations

from pathlib import Path

# Java SE major → class-file major (https://docs.oracle.com/javase/specs/)
_JAVA_TO_CLASS_MAJOR: dict[int, int] = {
    8: 52,
    9: 53,
    10: 54,
    11: 55,
    12: 56,
    13: 57,
    14: 58,
    15: 59,
    16: 60,
    17: 61,
    18: 62,
    19: 63,
    20: 64,
    21: 65,
}


def target_java_to_class_major(target_java: int) -> int:
    if target_java in _JAVA_TO_CLASS_MAJOR:
        return _JAVA_TO_CLASS_MAJOR[target_java]
    if target_java < 8:
        raise ValueError(f"unsupported target_java: {target_java}")
    # Java N (N>=8) class major is 44+N
    return 44 + target_java


def read_class_major(path: Path) -> int:
    data = path.read_bytes()
    if len(data) < 8 or data[:4] != b"\xca\xfe\xba\xbe":
        raise ValueError(f"not a class file: {path}")
    return int.from_bytes(data[6:8], "big")


def scan_class_majors(classes_root: Path) -> list[tuple[Path, int]]:
    if not classes_root.is_dir():
        return []
    results: list[tuple[Path, int]] = []
    for path in sorted(classes_root.rglob("*.class")):
        if path.name.endswith("module-info.class"):
            continue
        results.append((path, read_class_major(path)))
    return results


def all_classes_meet_target(
    classes_root: Path, *, target_java: int
) -> tuple[bool, str]:
    required = target_java_to_class_major(target_java)
    majors = scan_class_majors(classes_root)
    if not majors:
        return False, f"no .class files under {classes_root}"
    below = [(p, m) for p, m in majors if m < required]
    if below:
        sample = ", ".join(f"{p.name}:{m}" for p, m in below[:5])
        return (
            False,
            f"{len(below)} class file(s) below major {required} (java {target_java}): {sample}",
        )
    return True, f"{len(majors)} class file(s) major>={required} (java {target_java})"
