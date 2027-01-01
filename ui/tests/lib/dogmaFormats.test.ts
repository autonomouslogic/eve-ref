import {describe, expect, it} from "vitest";
import {formatDogmaValue} from "../../lib/dogmaFormats";

describe("formatDogmaValue", () => {
	it.each([
		[2459, 1500000, "1,500,000 SP"],
		[2461, 50000, "50,000 SP"],
		[6214, 2000000, "2,000,000 SP"],
		[419, 900000, "900,000 SP"],
	])("formats skill points attribute %i value %f as %s", (attributeId: number, value: number, expected: string) => {
		expect(formatDogmaValue(attributeId, value)).toEqual(expected);
	});

	it.each([
		[1032, 1, "1.0"],
		[1946, 0.1, "0.1"],
	])("formats security status attribute %i value %f as %s", (attributeId: number, value: number, expected: string) => {
		expect(formatDogmaValue(attributeId, value)).toEqual(expected);
	});

	it.each([
		[0.2, "+0.2 AU/s"],
		[-1.5, "-1.5 AU/s"],
		[0, "0 AU/s"],
	])("signs warp speed value %f as %s", (value: number, expected: string) => {
		expect(formatDogmaValue(1950, value)).toEqual(expected);
	});

	it.each([
		[2761, 0, "Tranquil"],
		[2761, 1, "Calm"],
		[2761, 6, "Cataclysmic"],
		[2270, 0, "None"],
		[2270, 4, "Torpedo Bomber"],
		[2429, 4, "Sphere"],
		[2581, 0, "Nullsec"],
		[2581, 2, "Highsec"],
		[1381, 1, "Class 1"],
		[1381, 7, "High-sec"],
		[1381, 12, "Thera"],
		[1381, 25, "Pochven"],
	])("labels enum attribute %i value %i as %s", (attributeId: number, value: number, expected: string) => {
		expect(formatDogmaValue(attributeId, value)).toEqual(expected);
	});

	it.each([
		[2761, 1002],
		[1381, -1],
		[1381, 10],
		[2429, 0],
		[2581, 1.5],
	])("returns undefined for unknown enum attribute %i value %f", (attributeId: number, value: number) => {
		expect(formatDogmaValue(attributeId, value)).toBeUndefined();
	});

	it("returns undefined for an attribute without an override", () => {
		expect(formatDogmaValue(481, 200000)).toBeUndefined();
	});

	it("returns undefined without an attribute ID", () => {
		expect(formatDogmaValue(undefined, 1)).toBeUndefined();
	});
});
