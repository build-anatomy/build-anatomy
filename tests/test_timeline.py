"""Tests for timeline module."""

from __future__ import annotations


from build_anatomy.timeline import detect_package_name, get_submodule


class TestDetectPackageName:
    """Tests for detect_package_name()."""

    def _make_events(self, paths: list[str]) -> list[dict]:
        return [{"name": p, "ts": 0, "dur": 1, "tid": 0} for p in paths]

    def test_standard_layout(self):
        events = self._make_events(
            [
                "numpy/core/_multiarray_umath.cpython-314-x86_64-linux-gnu.so",
                "numpy/random/_generator.cpython-314-x86_64-linux-gnu.so",
                "numpy/linalg/_linalg.cpython-314-x86_64-linux-gnu.so",
            ]
        )
        assert detect_package_name(events) == "numpy"

    def test_src_layout(self):
        events = self._make_events(
            [
                "src/skimage/_shared/geometry.cpython-314-x86_64-linux-gnu.so",
                "src/skimage/morphology/_skeletonize.cpython-314-x86_64-linux-gnu.so",
                "src/skimage/feature/_cascade.cpython-314-x86_64-linux-gnu.so",
            ]
        )
        assert detect_package_name(events) == "skimage"

    def test_mismatched_name(self):
        """Project name 'scikit-learn' but paths use 'sklearn'."""
        events = self._make_events(
            [
                "sklearn/tree/_tree.cpython-314-x86_64-linux-gnu.so",
                "sklearn/ensemble/_gradient_boosting.cpython-314-x86_64-linux-gnu.so",
                "sklearn/svm/_libsvm.cpython-314-x86_64-linux-gnu.so",
            ]
        )
        assert detect_package_name(events) == "sklearn"

    def test_no_extension_modules(self):
        events = self._make_events(
            [
                "numpy/core/config.h",
                "numpy/core/include/numpy/numpyconfig.h",
            ]
        )
        assert detect_package_name(events) is None

    def test_empty_events(self):
        assert detect_package_name([]) is None

    def test_mixed_paths(self):
        """Extension modules mixed with non-extension targets."""
        events = self._make_events(
            [
                "scipy/special/cython_special.cpython-314-x86_64-linux-gnu.so",
                "scipy/special/config.h",
                "scipy/linalg/_fblas.cpython-314-x86_64-linux-gnu.so",
                "subprojects/xsimd/include/xsimd/xsimd.hpp",
            ]
        )
        assert detect_package_name(events) == "scipy"

    def test_windows_pyd(self):
        events = self._make_events(
            [
                "numpy\\core\\_multiarray_umath.pyd",
                "numpy\\random\\_generator.pyd",
            ]
        )
        assert detect_package_name(events) == "numpy"


class TestGetSubmodule:
    """Tests for get_submodule()."""

    def test_standard_path(self):
        assert (
            get_submodule("numpy/random/_generator.cpython-314.so", "numpy") == "random"
        )

    def test_root_level_file(self):
        assert get_submodule("numpy/__init__.cpython-314.so", "numpy") is None

    def test_subprojects(self):
        assert (
            get_submodule("subprojects/xsimd/include/xsimd.hpp", "numpy")
            == "submodules"
        )

    def test_submodules_dir(self):
        assert get_submodule("submodules/foo/bar.so", "numpy") == "submodules"

    def test_case_insensitive_match(self):
        assert get_submodule("NumPy/random/_gen.cpython-314.so", "numpy") == "random"

    def test_no_project_name_auto_detects(self):
        """Without project_name, auto-detects from first path component."""
        assert get_submodule("sklearn/tree/_tree.cpython-314.so") == "tree"

    def test_project_name_not_in_path(self):
        """When project_name doesn't appear in path, return None (not parts[0])."""
        result = get_submodule("sklearn/tree/_tree.cpython-314.so", "scikit-learn")
        assert result is None

    def test_src_layout_with_correct_name(self):
        assert (
            get_submodule("src/skimage/morphology/_skel.cpython-314.so", "skimage")
            == "morphology"
        )

    def test_single_component_path(self):
        assert get_submodule("_core.cpython-314.so", "numpy") is None

    def test_windows_backslashes(self):
        assert get_submodule("numpy\\random\\_gen.cpython-314.so", "numpy") == "random"
