// Public browser entry point for new frontends. Importing it does not mount a page.
export { createRunningMap, facilityIcon, facilityTitle } from "./running-map.js?v=gps-follow2";
export { createRunRecorder } from "./run-recorder.js?v=gps-follow2";
export { createGpsDistanceTracker, gpsDistanceMeters } from "./gps-distance.js?v=gps-follow2";
export { createLocationTracker, validFix, supportsLocalPosition } from "../api/location.js?v=modules1";
export { searchNearby, inCampusArea } from "../api/facilities.js?v=outdoor2";
export { planRoute, query, areaAt, locate, weatherAtPosition, routeCandidates } from "../api/outdoors.js?v=outdoor2";
