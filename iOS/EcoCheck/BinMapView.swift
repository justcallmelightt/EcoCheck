import CoreLocation
import MapKit
import SwiftUI

@MainActor
final class MapLocation: NSObject, ObservableObject, @preconcurrency CLLocationManagerDelegate {
    @Published var coordinate: CLLocationCoordinate2D?
    @Published var message: String?
    private let manager = CLLocationManager()

    override init() {
        super.init()
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyHundredMeters
    }

    func start() {
        switch manager.authorizationStatus {
        case .authorizedAlways, .authorizedWhenInUse: manager.requestLocation()
        case .notDetermined: manager.requestWhenInUseAuthorization()
        default: message = "위치 권한이 없습니다."
            }
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        if manager.authorizationStatus == .authorizedAlways || manager.authorizationStatus == .authorizedWhenInUse {
            manager.requestLocation()
        }
    }

    func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let latest = locations.last else { return }
        coordinate = latest.coordinate
        message = nil
    }

    func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        message = "현재 위치를 가져오지 못해 신림역 주변에 표시합니다."
    }
}

struct BinMapView: View {
    var onNavigate: (String) -> Void = { _ in }
    @StateObject private var location = MapLocation()
    @State private var bins: NearbyBins?
    @State private var errorMessage: String?
    @State private var selectedType = "all"
    @State private var loading = false
    @State private var needsRefresh = false
    @State private var searchText = ""
    @State private var selectedBin: NearbyBin?
    @State private var panelCollapsed = true
    @State private var centerOnNextLocation = false
    @State private var viewportRefreshTask: Task<Void, Never>?
    @GestureState private var panelDragTranslation: CGFloat = 0
    @State private var cameraCenter = CLLocationCoordinate2D(latitude: 37.484335, longitude: 126.92964)
    @State private var viewport = MKCoordinateRegion(
        center: CLLocationCoordinate2D(latitude: 37.484335, longitude: 126.92964),
        latitudinalMeters: 1_200, longitudinalMeters: 1_200)

    private var panelHeight: CGFloat {
        min(300, max(76, (panelCollapsed ? 82 : 230) - panelDragTranslation))
    }

    var body: some View {
        GeometryReader { geometry in
            ZStack(alignment: .top) {
                BinMarkerMapView(center: cameraCenter, bins: filteredBins, selectedBin: $selectedBin) { region in
                    viewport = region
                    viewportRefreshTask?.cancel()
                    viewportRefreshTask = Task {
                        try? await Task.sleep(for: .milliseconds(350))
                        guard !Task.isCancelled else { return }
                        await refresh()
                    }
                }
                    .ignoresSafeArea()
                LinearGradient(colors: [Color(red: 192/255, green: 251/255, blue: 62/255).opacity(0.26), .clear],
                               startPoint: .top, endPoint: .bottom)
                    .frame(height: 210)
                    .ignoresSafeArea(edges: .top)
                    .allowsHitTesting(false)
                VStack(spacing: 12) {
                    HStack(spacing: 10) {
                        Image(systemName: "magnifyingglass").font(.system(size: 19))
                        TextField("주변 수거함·배출 장소 검색", text: $searchText)
                            .font(.custom("Pretendard-Regular", size: 15))
                            .submitLabel(.search)
                    }
                    .padding(.horizontal, 20).frame(height: 52)
                    .background(.white, in: Capsule())
                    .shadow(color: .black.opacity(0.08), radius: 8, y: 4)
                    .padding(.horizontal, 29)
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 6) {
                            filterChip("전체", value: "all")
                            filterChip("재활용", value: "recycling")
                            filterChip("일반", value: "general")
                        }
                        .padding(.horizontal, 24)
                    }
                }
                .padding(.top, max(60, geometry.safeAreaInsets.top + 10))
                VStack(spacing: 0) {
                    HStack {
                        Spacer()
                        Button {
                            if let coordinate = location.coordinate { cameraCenter = coordinate }
                            else { centerOnNextLocation = true; location.start() }
                        } label: {
                            Image(systemName: "location").font(.system(size: 22))
                                .frame(width: 48, height: 48)
                                .background(.white, in: Circle())
                                .shadow(color: .black.opacity(0.08), radius: 8, y: 4)
                        }
                        .accessibilityLabel("내 위치에서 다시 찾기")
                    }
                    .padding(.trailing, 28).padding(.bottom, 18)
                    resultPanel
                    mapTabBar
                }
                .frame(maxHeight: .infinity, alignment: .bottom)
            }
            .frame(width: geometry.size.width, height: geometry.size.height)
        }
        .foregroundStyle(Color(red: 31/255, green: 39/255, blue: 36/255))
        .toolbar(.hidden, for: .navigationBar)
        .task {
            location.start()
            await refresh()
        }
        .onChange(of: location.coordinate?.latitude) { _, _ in
            if centerOnNextLocation, let coordinate = location.coordinate {
                centerOnNextLocation = false
                cameraCenter = coordinate
            }
        }
        .onChange(of: selectedType) { _, _ in Task { await refresh() } }
        .onChange(of: selectedBin?.id) { _, id in
            if id != nil { panelCollapsed = false }
        }
        .onDisappear { viewportRefreshTask?.cancel() }
    }

    private var mapTabBar: some View {
        HStack(alignment: .bottom, spacing: 0) {
            mapTab("EcoTabHome", "홈")
            mapTab("EcoTabClock", "기록")
            mapTab("EcoTabScan", "스캔")
            mapTab("EcoTabMap", "지도")
            mapTab("EcoTabProfile", "마이페이지")
        }
        .padding(.horizontal, 24)
        .padding(.bottom, 30)
        .frame(height: 104, alignment: .bottom)
        .frame(maxWidth: .infinity)
        .background(.white)
    }

    private func mapTab(_ image: String, _ title: String) -> some View {
        Button { if title != "지도" { onNavigate(title) } } label: {
            VStack(spacing: 4) {
                Image(image).resizable().renderingMode(.template).scaledToFit()
                    .frame(width: title == "스캔" ? 35 : 39, height: title == "스캔" ? 35 : 39)
                    .frame(width: title == "스캔" ? 61 : 39, height: title == "스캔" ? 61 : 39)
                    .background(title == "스캔" ? Color(red: 192/255, green: 251/255, blue: 62/255) : .clear,
                                in: Circle())
                Text(title).font(.custom("Pretendard-Medium", size: 11))
                    .lineLimit(1).minimumScaleFactor(0.8)
            }
            .foregroundStyle(title == "지도" || title == "스캔" ? .black : Color(red: 125/255, green: 125/255, blue: 125/255))
            .frame(maxWidth: .infinity)
            .contentShape(Rectangle())
        }
        .buttonStyle(MapPressStyle())
    }

    private var filteredBins: [NearbyBin] {
        let items = bins?.items ?? []
        guard !searchText.isEmpty else { return items }
        return items.filter { $0.bin.address.localizedCaseInsensitiveContains(searchText) }
    }

    private func filterChip(_ title: String, value: String) -> some View {
        Button { selectedType = value; selectedBin = nil } label: {
            Text(title).font(.custom("Pretendard-SemiBold", size: 13))
                .foregroundStyle(selectedType == value ? .white : Color(red: 68/255, green: 68/255, blue: 68/255))
                .padding(.horizontal, 18).frame(height: 34)
                .background(selectedType == value ? .black : .white, in: Capsule())
                .shadow(color: .black.opacity(0.08), radius: 8, y: 4)
        }
        .buttonStyle(MapPressStyle())
    }

    private var resultPanel: some View {
        VStack(alignment: .leading, spacing: 12) {
            Capsule().fill(Color(red: 217/255, green: 217/255, blue: 217/255))
                .frame(width: 40, height: 4).frame(maxWidth: .infinity)
            if panelCollapsed {
                HStack(spacing: 10) {
                    Text(selectedBin.map { panelTitle(for: $0) } ?? "주변 수거함")
                        .font(.custom("Pretendard-Bold", size: 16))
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    Text(loading ? "조회 중" : errorMessage != nil ? "조회 실패" : "\(filteredBins.count)개")
                        .font(.custom("Pretendard-Medium", size: 13)).foregroundStyle(.secondary)
                    Image(systemName: "chevron.up")
                        .font(.system(size: 12, weight: .semibold)).foregroundStyle(.secondary)
                }
                .contentShape(Rectangle())
                .onTapGesture {
                    withAnimation(.spring(response: 0.36, dampingFraction: 0.88)) {
                        panelCollapsed = false
                    }
                }
            } else if let selectedBin {
                Text(locationTitle(for: selectedBin))
                    .font(.custom("Pretendard-Bold", size: 19))
                Text(selectedBin.bin.address)
                    .font(.custom("Pretendard-Regular", size: 13)).foregroundStyle(.secondary)
                if selectedBin.bin.coordinateKind != "actual_bin_location" {
                    Text("표시된 점은 실제 수거함 위치로 확인되지 않았어요. 현장에서 주소와 주변 설명을 확인해 주세요.")
                        .font(.custom("Pretendard-Regular", size: 12)).foregroundStyle(.secondary)
                }
                if let latitude = selectedBin.bin.latitude, let longitude = selectedBin.bin.longitude {
                    Button {
                        let destination = MKMapItem(placemark: MKPlacemark(coordinate: CLLocationCoordinate2D(latitude: latitude, longitude: longitude)))
                        destination.name = selectedBin.bin.address
                        destination.openInMaps(launchOptions: [MKLaunchOptionsDirectionsModeKey: MKLaunchOptionsDirectionsModeWalking])
                    } label: {
                        Label(selectedBin.bin.coordinateKind == "actual_bin_location" ? "길 찾기" : "기준 위치로 길 찾기", systemImage: "location.north.fill")
                            .font(.custom("Pretendard-SemiBold", size: 16))
                            .frame(maxWidth: .infinity).frame(height: 52)
                            .foregroundStyle(.white)
                            .background(Color(red: 31/255, green: 39/255, blue: 36/255), in: Capsule())
                    }
                    .buttonStyle(MapPressStyle())
                }
            } else {
                Text("주변 수거함")
                    .font(.custom("Pretendard-Bold", size: 19))
                if loading { ProgressView("주변 수거함을 불러오는 중…") }
                else if let errorMessage { Text(errorMessage).font(.custom("Pretendard-Regular", size: 13)).foregroundStyle(.secondary) }
                else { Text("표시된 핀을 눌러 위치를 확인하세요 · \(filteredBins.count)개")
                    .font(.custom("Pretendard-Regular", size: 13)).foregroundStyle(.secondary) }
                if let message = location.message { Text(message).font(.caption).foregroundStyle(.secondary) }
                if let notice = bins?.notice { Text(notice).font(.caption2).foregroundStyle(.secondary) }
                Button("다시 조회") { Task { await refresh() } }.disabled(loading)
                    .font(.custom("Pretendard-SemiBold", size: 15))
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 29).padding(.top, 10)
        .frame(maxWidth: .infinity).frame(height: panelHeight, alignment: .topLeading)
        .background(.white, in: UnevenRoundedRectangle(topLeadingRadius: 30, topTrailingRadius: 30))
        .clipped()
        .shadow(color: .black.opacity(0.1), radius: 10, y: -4)
        .contentShape(Rectangle())
        .gesture(
            DragGesture(minimumDistance: 6)
                .updating($panelDragTranslation) { value, state, _ in
                    state = value.translation.height
                }
                .onEnded { value in
                    let predicted = value.predictedEndTranslation.height
                    withAnimation(.spring(response: 0.36, dampingFraction: 0.88)) {
                        if predicted > 45 { panelCollapsed = true }
                        else if predicted < -45 { panelCollapsed = false }
                    }
                }
        )
        .accessibilityAction(named: Text(panelCollapsed ? "패널 펼치기" : "패널 접기")) {
            withAnimation(.spring(response: 0.36, dampingFraction: 0.88)) {
                panelCollapsed.toggle()
            }
        }
    }

    private func panelTitle(for bin: NearbyBin) -> String {
        locationTitle(for: bin)
    }

    private func locationTitle(for bin: NearbyBin) -> String {
        switch bin.bin.coordinateKind {
        case "actual_bin_location": return "확인된 수거함 위치"
        case "bus_stop_proxy": return "버스정류소 기준 위치"
        case "subway_exit_proxy": return "지하철 출구 기준 위치"
        case "building_entrance_proxy": return "건물 출입구 기준 위치"
        default: return "확인되지 않은 기준 위치"
        }
    }

    @MainActor private func refresh() async {
        if loading { needsRefresh = true; return }
        loading = true
        errorMessage = nil
        defer {
            loading = false
            if needsRefresh {
                needsRefresh = false
                Task { await refresh() }
            }
        }
        do {
            let south = max(37, viewport.center.latitude - viewport.span.latitudeDelta / 2)
            let north = min(38, viewport.center.latitude + viewport.span.latitudeDelta / 2)
            let west = max(126, viewport.center.longitude - viewport.span.longitudeDelta / 2)
            let east = min(128, viewport.center.longitude + viewport.span.longitudeDelta / 2)
            guard south < north, west < east else {
                bins = nil
                selectedBin = nil
                errorMessage = "서울 지역에서 지도를 이동해 조회해 주세요."
                return
            }
            bins = try await EcoCheckAPI.shared.binsInViewport(
                south: south, west: west, north: north, east: east, type: selectedType)
            if let selectedBin, !(bins?.items.contains(where: { $0.id == selectedBin.id }) ?? false) {
                self.selectedBin = nil
            }
        } catch {
            bins = nil
            selectedBin = nil
            panelCollapsed = false
            errorMessage = "위치를 불러오지 못했어요. 서버 연결을 확인하고 다시 조회해 주세요."
        }
    }
}

private struct BinMarkerMapView: UIViewRepresentable {
    let center: CLLocationCoordinate2D
    let bins: [NearbyBin]
    @Binding var selectedBin: NearbyBin?
    let onRegionChange: (MKCoordinateRegion) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    final class Coordinator: NSObject, MKMapViewDelegate {
        var parent: BinMarkerMapView
        var annotations: [BinAnnotation] = []
        var lastRequestedCenter: CLLocationCoordinate2D?
        init(_ parent: BinMarkerMapView) { self.parent = parent }
        func mapView(_ mapView: MKMapView, didSelect view: MKAnnotationView) {
            guard let bin = (view.annotation as? BinAnnotation)?.bin else { return }
            parent.selectedBin = bin
        }
        func mapView(_ mapView: MKMapView, regionDidChangeAnimated animated: Bool) {
            parent.onRegionChange(mapView.region)
        }
        func mapView(_ mapView: MKMapView, viewFor annotation: MKAnnotation) -> MKAnnotationView? {
            if let cluster = annotation as? MKClusterAnnotation {
                let view = MKMarkerAnnotationView(annotation: cluster, reuseIdentifier: "EcoBinCluster")
                view.markerTintColor = UIColor(red: 31/255, green: 39/255, blue: 36/255, alpha: 1)
                view.glyphText = "\(cluster.memberAnnotations.count)"
                view.glyphTintColor = .white
                view.titleVisibility = .hidden
                view.subtitleVisibility = .hidden
                return view
            }
            guard annotation is BinAnnotation else { return nil }
            let view = MKMarkerAnnotationView(annotation: annotation, reuseIdentifier: "EcoBin")
            view.markerTintColor = UIColor(red: 192/255, green: 251/255, blue: 62/255, alpha: 1)
            view.glyphImage = UIImage(systemName: "trash.fill")
            view.glyphTintColor = .black
            view.titleVisibility = .hidden
            view.subtitleVisibility = .hidden
            view.clusteringIdentifier = "EcoBinCluster"
            return view
        }
    }

    func makeUIView(context: Context) -> MKMapView {
        let map = MKMapView(frame: .zero)
        map.delegate = context.coordinator
        let style = MKStandardMapConfiguration(emphasisStyle: .muted)
        style.pointOfInterestFilter = MKPointOfInterestFilter(including: [.publicTransport])
        map.preferredConfiguration = style
        map.setRegion(region, animated: false)
        context.coordinator.lastRequestedCenter = center
        return map
    }

    func updateUIView(_ map: MKMapView, context: Context) {
        context.coordinator.parent = self
        if let previous = context.coordinator.lastRequestedCenter,
           abs(previous.latitude - center.latitude) > 0.00001 || abs(previous.longitude - center.longitude) > 0.00001 {
            map.setRegion(region, animated: true)
            context.coordinator.lastRequestedCenter = center
        }
        let previousIDs = context.coordinator.annotations.map { $0.bin.id }
        let updatedIDs = bins.map(\.id)
        if previousIDs != updatedIDs {
            map.removeAnnotations(context.coordinator.annotations)
            context.coordinator.annotations = bins.compactMap { item in
                guard let lat = item.bin.latitude, let lng = item.bin.longitude else { return nil }
                return BinAnnotation(bin: item, coordinate: CLLocationCoordinate2D(latitude: lat, longitude: lng))
            }
            map.addAnnotations(context.coordinator.annotations)
        }
    }

    private var region: MKCoordinateRegion {
        MKCoordinateRegion(center: center,
                          latitudinalMeters: 1_200,
                          longitudinalMeters: 1_200)
    }
}

private final class BinAnnotation: NSObject, MKAnnotation {
    let bin: NearbyBin
    let coordinate: CLLocationCoordinate2D
    var title: String? { bin.bin.address }
    init(bin: NearbyBin, coordinate: CLLocationCoordinate2D) {
        self.bin = bin
        self.coordinate = coordinate
    }
}

private struct MapPressStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.96 : 1)
            .animation(.spring(response: 0.3, dampingFraction: 1), value: configuration.isPressed)
    }
}
