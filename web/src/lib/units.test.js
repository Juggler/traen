import { describe, expect, it } from "vitest";
import {
  anchorWords, bare, borg, compass, km, kmh, measure, metresOf, pace, paceUnit, reading, signed, speedText, tempC, total, whole,
  windMs,
} from "./units.js";

// The one reading of "this measure is a distance": the profile's widths and labels, the plan's
// distance and a done distance's unit all take it from here.
describe("metresOf", () => {
  it("reads a distance as the plan writes it, in metres or kilometres", () => {
    expect(metresOf("10 km")).toBe(10000);
    expect(metresOf("2.5 km")).toBe(2500);
    expect(metresOf("1,500 m")).toBe(1500);
    expect(metresOf("400m")).toBe(400);
    expect(metresOf(" 400 m ")).toBe(400);
  });

  it("reads nothing else as one: a time, a set, a bare number", () => {
    for (const measure of ["5 min", "20 s", "open", "2 × 400 m", "400", 400, "", null, undefined]) {
      expect(metresOf(measure)).toBe(null);
    }
  });
});

describe("numbers with their units, on the charts", () => {
  it("writes a distance as the server's km_text does: a tenth under 10 km, whole from there", () => {
    expect(km(2.46)).toBe("2.5");
    expect(km(0.4)).toBe("0.4");
    expect(km(9.94)).toBe("9.9");
    expect(km(9.96)).toBe("10");
    expect(km(42.2)).toBe("42");
    expect(km(1204.4)).toBe("1,204");
    expect(km(null)).toBe("—");
  });

  it("says a total in its unit", () => {
    expect(total(312.4, "h")).toBe("312 h");
    expect(total(2.46, "km")).toBe("2.5 km");
    expect(total(4210, "TSS")).toBe("4,210 TSS");
    expect(total(undefined, "h")).toBe("—");
  });

  it("signs with a true minus and leaves zero bare", () => {
    expect(signed(2.44, 1)).toBe("+2.4");
    expect(signed(-1.06, 1)).toBe("−1.1");
    expect(signed(0.04, 1)).toBe("0.0");
    expect(signed(null)).toBe("—");
  });

  it("prints whole numbers with a separator, a half to the even number", () => {
    expect(whole(1243.4)).toBe("1,243");
    expect([whole(218.5), whole(219.5), whole(-2.5)]).toEqual(["218", "220", "-2"]);
  });

  it("prints a reading whole from 100, with one decimal from 10 and two below", () => {
    expect(reading(1.3172)).toBe("1.32");
    expect(reading(63.27)).toBe("63.3");
    expect(reading(237)).toBe("237");
    expect(reading(4128)).toBe("4,128");
    expect(reading(-4.3)).toBe("−4.30");
    expect(reading(52)).toBe("52");
    expect(reading(null)).toBe("—");
  });

  it("turns a speed into a pace per sport, as the copy rules write it", () => {
    expect(pace(3.625)).toBe("4:36 /km");
    expect(pace(0.9896, "swim")).toBe("1:41 /100 m");
    expect(measure(245, "W", "bike")).toBe("245 W");
    expect(measure(3.625, "m/s", "run")).toBe("4:36 /km");
    expect(bare("245 W")).toBe("245");
    expect(bare("4:36 /km")).toBe("4:36");
    expect(bare("1:41 /100 m")).toBe("1:41");
  });

  it("writes an effort's anchor in the screen's words", () => {
    expect(["5s", "20min", "1mile", "400m", "5km"].map(anchorWords)).toEqual(["5 s", "20 min", "1 mile", "400 m", "5 km"]);
  });

});

describe("numbers with their units, on the activity screen", () => {
  it("pace from speed per sport, the swim's per 100 m as the copy rules write it", () => {
    expect(pace(2.78, "run")).toBe("6:00 /km");   // 1000/2.78 ≈ 359.7 s
    expect(pace(1.42, "swim")).toBe("1:10 /100 m"); // 100/1.42 ≈ 70.4 s; the copy rules write "/100 m"
    expect(pace(0, "run")).toBe("—");
    expect(pace(-1, "run")).toBe("—");
    expect(paceUnit("swim")).toBe("/100 m");
    expect(paceUnit("bike")).toBe("/km");
    expect(pace(null, "run")).toBe("—");
  });
  it("a recorded speed: km/h on a ride, a pace on anything else", () => {
    expect(speedText(9, "bike")).toBe("32.4 km/h");
    expect(speedText(3.625, "run")).toBe("4:36 /km");
    expect(speedText(1, "swim")).toBe("1:40 /100 m");
    expect(speedText(0, "bike")).toBe("—");
    expect(speedText(null, "bike")).toBe("—");
    // The number alone, for a stat cell that sets "km/h" apart: the one km/h rule either way.
    expect(kmh(9)).toBe("32.4");
    expect(kmh(null)).toBe("—");
  });
  it("units", () => {
    expect(tempC(25.6)).toBe("25.6 °C");
    expect(windMs(7.2)).toBe("7.2 m/s");
    expect(borg(20)).toBe("2");     // Borg CR10 ×10
    expect(borg(35)).toBe("3.5");
    expect(compass(45)).toBe("NE");
    expect(compass(0)).toBe("N");
  });
});
