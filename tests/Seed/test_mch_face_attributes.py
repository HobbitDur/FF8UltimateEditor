"""The face word +0x08 makes a field model face semi-transparent; byte +0x1D only moves it in depth."""
import pytest

from FF8GameData.mch.mchanalyser import mch_texture_group, mch_texture_id, mch_texture_is_semi, mch_face_depth_bias


@pytest.mark.parametrize("flags, depth_bias, semi", [(1, 0x7F, False), (1, 0xFF, False), (5, 0x7F, True), (5, 0x00, True)])
def test_only_the_flag_makes_a_face_semi_transparent(flags, depth_bias, semi):
    tex_id = mch_texture_id(2, depth_bias, flags)
    assert mch_texture_is_semi(tex_id) is semi
    assert mch_texture_group(tex_id) == 2 and mch_face_depth_bias(tex_id) == depth_bias
