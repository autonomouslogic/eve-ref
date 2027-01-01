import {describe, expect, it} from "vitest";
import {METERS_PER_AU, scaleDistance} from "../../lib/distanceUtils";

describe("scaleDistance", () => {
	it("uses the IAU astronomical unit length", () => {
		expect(METERS_PER_AU).toEqual(149597870700);
	});

	it.each([
		[0, 0, "m"],
		[5000, 5000, "m"],
		[999999, 999999, "m"],
	])("keeps %f m in metres", (meters: number, value: number, unit: string) => {
		expect(scaleDistance(meters)).toEqual({value, unit});
	});

	it("switches to kilometres from one thousand kilometres", () => {
		expect(scaleDistance(2500000)).toEqual({value: 2500, unit: "km"});
	});

	it("switches to astronomical units from one AU", () => {
		expect(scaleDistance(METERS_PER_AU)).toEqual({value: 1, unit: "AU"});
	});

	it("shows the maximum directional scan range in AU", () => {
		const result = scaleDistance(2147483647000);
		expect(result.unit).toEqual("AU");
		expect(result.value).toBeCloseTo(14.36, 2);
	});

	it("keeps the sign for negative distances", () => {
		expect(scaleDistance(-2500000)).toEqual({value: -2500, unit: "km"});
	});
});
