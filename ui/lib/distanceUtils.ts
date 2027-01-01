export const METERS_PER_KM = 1000;
export const METERS_PER_AU = 149597870700;
const KM_THRESHOLD_METERS = 1000000;

export type ScaledDistance = {
	value: number,
	unit: "m" | "km" | "AU"
};

export function scaleDistance(meters: number): ScaledDistance {
	if (Math.abs(meters) >= METERS_PER_AU) {
		return {value: meters / METERS_PER_AU, unit: "AU"};
	}
	if (Math.abs(meters) >= KM_THRESHOLD_METERS) {
		return {value: meters / METERS_PER_KM, unit: "km"};
	}
	return {value: meters, unit: "m"};
}
