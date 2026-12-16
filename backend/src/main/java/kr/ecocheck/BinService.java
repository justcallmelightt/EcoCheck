package kr.ecocheck;

import java.sql.SQLException;
import java.util.*;
import kr.ecocheck.Models.*;

final class BinService {
  private final ScanRepository db;

  BinService(ScanRepository db) {
    this.db = db;
  }

  List<NearbyBin> nearby(double lat, double lng, double radius, String type) throws SQLException {
    if (!Double.isFinite(lat)
        || !Double.isFinite(lng)
        || lat < 37
        || lat > 38
        || lng < 126
        || lng > 128
        || !Double.isFinite(radius)
        || radius < 100
        || radius > 5000
        || !Set.of("all", "general", "recycling", "unknown").contains(type))
      throw new ApiException(400, "INVALID_LOCATION", "서울 주변 좌표와 반경 100~5000m, 올바른 type을 입력해주세요.");
    return db.bins(lat, lng, radius, type).stream()
        .filter(b -> b.latitude() != null && b.longitude() != null)
        .map(b -> new NearbyBin(b, distance(lat, lng, b.latitude(), b.longitude())))
        .filter(b -> b.distanceMeters() <= radius)
        .sorted(Comparator.comparingDouble(NearbyBin::distanceMeters))
        .limit(100)
        .toList();
  }

  List<NearbyBin> inBounds(double south, double west, double north, double east, String type)
      throws SQLException {
    if (!Double.isFinite(south) || !Double.isFinite(west) || !Double.isFinite(north)
        || !Double.isFinite(east) || south < 37 || north > 38 || west < 126 || east > 128
        || south >= north || west >= east || !Set.of("all", "general", "recycling", "unknown").contains(type))
      throw new ApiException(400, "INVALID_BOUNDS", "서울 주변의 올바른 지도 범위와 type을 입력해주세요.");
    var matches = db.binsInBounds(south, west, north, east, type);
    if (matches.size() > 6000)
      throw new ApiException(400, "MAP_TOO_WIDE", "표시할 위치가 너무 많습니다. 지도를 확대해주세요.");
    double centerLat = (south + north) / 2, centerLng = (west + east) / 2;
    return matches.stream()
        .filter(b -> b.latitude() != null && b.longitude() != null)
        .map(b -> new NearbyBin(b, distance(centerLat, centerLng, b.latitude(), b.longitude())))
        .toList();
  }

  static double distance(double lat1, double lng1, double lat2, double lng2) {
    double a =
        Math.pow(Math.sin(Math.toRadians(lat2 - lat1) / 2), 2)
            + Math.cos(Math.toRadians(lat1))
                * Math.cos(Math.toRadians(lat2))
                * Math.pow(Math.sin(Math.toRadians(lng2 - lng1) / 2), 2);
    return 6_371_000 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(Math.max(0, 1 - a)));
  }
}
