"""Tests for intensity histogram computation."""


import pytest

from traen.transformers.histogram import bin_value, compute_intensity_histogram


class TestPowerHistogram:
    def test_constant_power_lands_in_single_bin(self):
        """All seconds at 200W should land in the 200 bin."""
        stream = [200] * 100
        result = compute_intensity_histogram(stream, metric="power")

        assert result["metric"] == "power"
        assert result["unit"] == "watts"
        assert result["bin_width"] == 5
        assert result["bins"] == {"200": 100}

    def test_power_bins_are_5w_wide(self):
        """203W and 204W are in the 200 bin; 205W is in the 205 bin."""
        stream = [203, 204, 205]
        result = compute_intensity_histogram(stream, metric="power")

        assert result["bins"] == {"200": 2, "205": 1}

    def test_power_below_floor_goes_to_cap(self):
        """Values below 50W go into the '<50' cap bin."""
        stream = [10, 30, 49]
        result = compute_intensity_histogram(stream, metric="power")

        assert result["bins"] == {"<50": 3}

    def test_power_above_ceiling_goes_to_cap(self):
        """Values above 600W go into the '>600' cap bin."""
        stream = [601, 700, 999]
        result = compute_intensity_histogram(stream, metric="power")

        assert result["bins"] == {">600": 3}

    def test_power_at_exact_floor_is_not_capped(self):
        """50W is the first regular bin, not the cap."""
        stream = [50]
        result = compute_intensity_histogram(stream, metric="power")

        assert result["bins"] == {"50": 1}

    def test_power_at_exact_ceiling_is_not_capped(self):
        """600W is in the 600 bin, not the cap."""
        stream = [600]
        result = compute_intensity_histogram(stream, metric="power")

        assert result["bins"] == {"600": 1}

    def test_empty_stream_returns_empty_bins(self):
        result = compute_intensity_histogram([], metric="power")

        assert result["bins"] == {}

    def test_zero_second_bins_are_omitted(self):
        """Only bins with data appear in the result."""
        stream = [150, 300]
        result = compute_intensity_histogram(stream, metric="power")

        assert set(result["bins"].keys()) == {"150", "300"}


class TestSpeedHistogram:
    def test_constant_speed_lands_in_single_bin(self):
        stream = [3.5] * 100
        result = compute_intensity_histogram(stream, metric="speed")

        assert result["metric"] == "speed"
        assert result["unit"] == "m/s"
        assert result["bin_width"] == 0.1
        assert result["bins"] == {"3.5": 100}

    def test_speed_bins_are_0_1_wide(self):
        """3.54 is in 3.5 bin; 3.55 is in 3.5 bin (floor); 3.6 is in 3.6 bin."""
        stream = [3.54, 3.55, 3.6]
        result = compute_intensity_histogram(stream, metric="speed")

        assert result["bins"] == {"3.5": 2, "3.6": 1}

    def test_speed_below_floor_goes_to_cap(self):
        stream = [0.5, 0.9]
        result = compute_intensity_histogram(stream, metric="speed")

        assert result["bins"] == {"<1.0": 2}

    def test_speed_above_ceiling_goes_to_cap(self):
        stream = [6.6, 7.0]
        result = compute_intensity_histogram(stream, metric="speed")

        assert result["bins"] == {">6.5": 2}

    def test_speed_at_exact_floor(self):
        stream = [1.0]
        result = compute_intensity_histogram(stream, metric="speed")

        assert result["bins"] == {"1.0": 1}

    def test_speed_at_exact_ceiling(self):
        """6.5 is in the 6.5 bin, not the cap."""
        stream = [6.5]
        result = compute_intensity_histogram(stream, metric="speed")

        assert result["bins"] == {"6.5": 1}


def test_a_bin_key_reads_back_as_the_value_it_stands_for():
    """A bin's middle; the open top bin one width past its edge, the open bottom bin half its edge."""
    assert bin_value("200", 5) == 202.5
    assert bin_value("3.5", 0.1) == pytest.approx(3.55)
    assert bin_value(">600", 5) == 605.0
    assert bin_value(">6.5", 0.1) == pytest.approx(6.6)
    assert bin_value("<50", 5) == 25.0
    assert bin_value("n/a", 5) is None
