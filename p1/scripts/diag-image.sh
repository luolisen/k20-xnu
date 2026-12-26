#!/bin/bash
# Repack only the small volume. Keep each reference tree for the independent reader.
set -eo pipefail
source "$(dirname "$0")/env.sh"
cp "$P1/vm/check-image.sh" "$W/vm/"
cd "$C/userland"
test -f root/etc/rc.jobs && cmp root/etc/rc.jobs "$P1/src/rc-jobs"
test -x root/bin/gl_test && test -f root/fw/a640_gmu.bin
variant=${1:-diag}
case "${P1_GL_DESKTOP:-0}" in
    0) ;;
    g7|refresh) [[ $variant == perf && ${P1_GL_SURFACES:-0} == 1 && ${P1_GL_REFRESH:-0} == 0 &&
          ${P1_SB_PREPARE:-0} == 1 && ${P1_SB_PROFILE:-warm} == warm && ${P1_SB_TODAY:-0} == 0 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_GL_REFRESH:-0}" in
    0) ;;
    1) [[ $variant == device && ${P1_GL_SURFACES:-0} == 1 && ${P1_LIFT_OBSERVER:-0} == 0 &&
          ${P1_STREAM_TEST:-0} == 0 && ${P1_SLPI:-0} == 0 && ${P1_RADIO_PAGES:-0} == 0 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_GNSS_CLIENT:-0}" in
    0) ;;
    1) [[ ${P1_QUIET_LOC:-0} == 1 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_QUIET_LOC:-0}" in
    0) ;;
    1) [[ $variant == device && ${P1_LIGHT:-0} == 1 && ${P1_CORE_TEST:-0} == 0 &&
          ${P1_DSP_PAIR:-0} == 1 && ${P1_ORBITS:-0} == 1 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_DSP_PAIR:-0}" in
    0) [[ ${P1_MOTION_REVISION:-0} != 159 && ${P1_MOTION_REVISION:-0} != 160 ]] || exit 2 ;;
    1) [[ $variant == device && ${P1_MOTION:-0} == 1 && ( ${P1_MOTION_REVISION:-0} == 159 || ${P1_MOTION_REVISION:-0} == 160 ) ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_MOTION:-0}" in
    0) ;;
    1) [[ ${P1_SENSOR_FILES:-0} == 1 && ${P1_SLPI:-0} == 1 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_SENSOR_FILES:-0}/${P1_SLPI:-0}" in
    0/0|0/1|1/1) ;;
    *) exit 2 ;;
esac
case "${P1_SLPI:-0}" in
    0) ;;
    1) [[ $variant == device && ${P1_GL_SURFACES:-0} == 1 && ${P1_LINK_HEALTH:-0} == 1 &&
          ${P1_CAMERA_UI:-0} == 0 && ${P1_NET_CHECK:-0} == 0 && ${P1_LIFT_OBSERVER:-0} == 0 &&
          ${P1_OEM_LIFT:-0} == 0 && ${P1_FRONT_WAKE:-0} == 0 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_IDS:-0}/${P1_ACCOUNT_PANEL:-0}" in
    0/0) ;;
    1/0|1/1) [[ ${P1_CATALOG:-0} == 1 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_CATALOG_STOCK:-0}" in
    0) ;;
    1) [[ ${P1_IDS:-0} == 1 && ${P1_ACCOUNT_PANEL:-0} == 0 && ${P1_CATALOG:-0} == 1 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_STORE_SENSE:-0}" in
    0) ;;
    1) [[ $variant == store && ${P1_STORE_MOTION:-0} == 1 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_STORE_MOTION:-0}" in
    0) ;;
    1) [[ $variant == store && ${P1_STORE_AV:-0} == 1 && ${P1_MOTION:-0} == 0 &&
          ${P1_SLPI:-0} == 0 && ${P1_DSP_PAIR:-0} == 0 && ${P1_SENSOR_FILES:-0} == 0 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_STORE_AV:-0}" in
    0) ;;
    1) [[ $variant == store && ${P1_CAMERA_AVC:-0} == 1 && ${P1_CAMERA_COMPATIBLE:-0} == 1 &&
          ${P1_CAMERA_AUDIO_CLOCK:-0} == 1 && ${P1_PREVIEW_NEON:-0} == 1 && ${P1_VIDEO_NEON:-0} == 1 &&
          ${P1_CAMERA_TUNING:-0} == 1 && ${P1_CAMERA_LIFETIME:-0} == 1 && ${P1_GL_SURFACES:-0} == 1 &&
          ${P1_CAMERA_UI:-0} == 0 && ${P1_CAMERA_DRAIN:-0} == 0 && ${P1_CAMERA_WRITER:-0} == 0 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_CATALOG:-0}" in
    0) ;;
    1) [[ $variant == audio && ${P1_LINK_HEALTH:-0} == 1 && ${P1_AV_MIC:-0} == 0 &&
          ${P1_GL_SURFACES:-0} == 1 && ${P1_RADIO_PAGES:-0} == 0 && ${P1_STREAM_TEST:-0} == 0 &&
          ${P1_NET_CHECK:-0} == 0 && ${P1_FRONT_WAKE:-0} == 0 && ${P1_OEM_LIFT:-0} == 0 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_AV_CAMERA:-0}" in
    0) ;;
    1) [[ $variant == camfront && ${P1_CAPTURE_RACE:-0} == 4 && ${P1_CAMERA_AVC:-0} == 1 &&
          ${P1_CAMERA_AUDIO_CLOCK:-0} == 1 && ${P1_CAMERA_DRAIN:-0} == 1 &&
          ${P1_DUAL_REAR:-0} == 0 && ${P1_FRONT_WATCH:-0} == 0 && ${P1_AV_MIC:-0} == 0 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_AV_MIC:-0}" in
    0) ;;
    1) [[ $variant == audio && ${P1_STREAM_TEST:-0} == 0 && ${P1_NET_CHECK:-0} == 0 &&
          ${P1_RADIO_PAGES:-0} == 0 && ${P1_FRONT_WAKE:-0} == 0 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_OEM_LIFT:-0}" in
    0) ;;
    1) [[ $variant == device && ${P1_LIFT_OBSERVER:-0} == 0 && ${P1_FRONT_WAKE:-0} == 0 &&
          ${P1_NET_CHECK:-0} == 0 && ${P1_RADIO_PAGES:-0} == 0 && ${P1_GL_SURFACES:-0} != check ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_FRONT_WAKE:-0}" in
    0) ;;
    1) [[ $variant == audio && ${P1_NET_CHECK:-0} == 1 && ${P1_RADIO_PAGES:-0} == 0 &&
          ${P1_LIFT_OBSERVER:-0} == 0 && ${P1_CAMERA_LIFETIME:-0} == 1 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_RADIO_PAGES:-0}" in
    0) ;;
    1) [[ $variant == audio && ${P1_NET_CHECK:-0} == 1 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_NET_CHECK:-0}" in
    0) ;;
    1) [[ $variant == audio && ${P1_STREAM_TEST:-0} == 1 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_STREAM_TEST:-0}" in
    0) ;;
    1) [[ $variant == audio && ${P1_LINK_HEALTH:-0} == 1 && ${P1_GL_SURFACES:-0} == 1 &&
          ${P1_CAMERA_TUNING:-0} == 1 && ${P1_VIDEO_COMPARE:-0} == 0 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_LINK_HEALTH:-0}" in
    0) ;;
    1) [[ $variant == camcycle || $variant == store || $variant == camwatch || $variant == device || $variant == audio ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_UI_GUARD:-0}" in
    0) ;;
    1) [[ $variant == camcycle && ${P1_CAM_CLOCK:-0} == 0 && ${P1_CAMERA_UI:-0} == 0 ]] || exit 2 ;;
    *) exit 2 ;;
esac
# Share the preview instrument builds, never the scheduled actions. The
# passive volume and its evidence have a separate name all the way to USB.
image_variant=$variant
if [[ $variant == camfront ]]; then
    [[ ${P1_GL_SURFACES:-0} == 1 && ${P1_CAMERA_TUNING:-0} == 1 && ${P1_CAMERA_LIFETIME:-0} == 1 &&
       ${P1_PREVIEW_NEON:-0} == 1 && ${P1_VIDEO_NEON:-0} == 1 && ${P1_OEM_LIFT:-0} == 0 &&
       ${P1_LIFT_OBSERVER:-0} == 0 && ${P1_CAMERA_UI:-0} == 1 ]] || exit 2
    export P1_FRONT_PREVIEW=1
    variant=device
else
    [[ ${P1_FRONT_PREVIEW:-0} == 0 ]] || exit 2
fi
if [[ $variant == camwatch ]]; then
    [[ ${P1_CAM_CLOCK:-0} == 0 && ${P1_CAMERA_UI:-0} == 1 &&
       ${P1_CAMERA_TUNING:-0} == 1 && ${P1_CAMERA_LIFETIME:-0} == 1 &&
       ${P1_CAMERA_QUEUE:-0} == 1 ]] || exit 2
    variant=camcycle
fi
case "${P1_CAMERA_LIFETIME:-0}" in
    0) ;;
    1) [[ "$variant" == camcycle || "$variant" == camgesture || ( ( "$variant" == store || "$variant" == audio || "$image_variant" == camfront ) && ${P1_CAMERA_TUNING:-0} == 1 ) ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_PREVIEW_NEON:-0}" in
    0) ;;
    1) [[ "$variant" == camcycle || "$variant" == camgesture || ( ( "$variant" == store || "$variant" == audio || "$image_variant" == camfront ) && ${P1_CAMERA_TUNING:-0} == 1 ) ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_VIDEO_NEON:-0}" in
    0) ;;
    1) [[ "${P1_PREVIEW_NEON:-0}" == 1 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_VIDEO_COMPARE:-0}" in
    0) ;;
    1) [[ ${P1_VIDEO_NEON:-0} == 1 && $image_variant == camcycle && ${P1_UI_GUARD:-0} == 1 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_CAMERA_QUEUE:-0}" in
    0) ;;
    1) [[ "$variant" == camcycle && "${P1_CAMERA_CPU:-0}" == 1 &&
          "${P1_CAMERA_LATENCY:-0}" == 1 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_CAMERA_CPU:-0}/${P1_CAMERA_QOS:-inherit}" in
    0/inherit) ;;
    1/inherit|1/initiated|1/interactive) [[ "${P1_CAMERA_LATENCY:-0}" == 1 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "${P1_CAMERA_LATENCY:-0}" in
    0) ;;
    1) [[ "$variant" == camcycle && "${P1_CAMERA_UI:-0}" == 1 &&
          ( "${P1_CAM_CLOCK:-0}" == 30 || "${P1_CAM_CLOCK:-0}" == rapid || "$image_variant" == camwatch ) &&
          "${P1_CAMERA_TUNING:-0}" == 1 ]] || exit 2 ;;
    *) exit 2 ;;
esac
case "$variant" in diag|metal|perf|gui|camera|radio|combined|device|data|field|store|audio|settings|camcycle|camgesture) ;; *) exit 2;; esac
tree=root
if [[ $variant != gui ]]; then
    tree="root-$image_variant"
    test ! -L "$tree"
    if [[ -e $tree ]]; then mv "$tree" "$(mktemp -d "$C/userland/.prior-diag.XXXXXX")/root"; fi
    cp -a root "$tree"
    install -m 0644 "$P1/src/rc-$image_variant" "$tree/etc/rc.jobs"
fi
if [[ $variant == metal ]]; then
    bash "$P1/scripts/build-metal-probe.sh"
    python3 "$P1/scripts/metal_probe.py" stage
fi
if [[ $variant == data || $variant == field || $variant == store ]]; then
    bash "$P1/scripts/build-lab.sh"
    install -m 0755 "$W/out/probes/init-data" "$tree/sbin/init"
    install -m 0755 "$W/out/probes/data-check" "$tree/bin/data-check"
    awk '/^exec \/sbin\/launchd.ios$/{print "/redwood/bin/data-check"} {print}' "$P1/src/rc-p1" > "$tree/etc/rc"
    chmod 0644 "$tree/etc/rc"
fi
if [[ $variant == perf || $variant == field || $variant == store || $variant == audio || $variant == settings || $variant == camcycle || $variant == camgesture || $variant == device ]]; then
    bash "$P1/scripts/build-sb.sh" "$variant"
    if [[ $variant == perf ]]; then install -m 0755 "$W/out/probes/ui-drag" "$tree/bin/ui-drag"; fi
    install -m 0755 "$W/out/probes/libhakios.sb.dylib" "$tree/lib/libhakios.sb.dylib"
    bash "$P1/scripts/build-probes.sh"
    if [[ $variant != device ]]; then install -m 0755 "$W/out/probes/hwtelemetry" "$tree/bin/hwtelemetry"; fi
fi
if [[ $variant == audio || $variant == store || ${P1_AV_CAMERA:-0} == 1 ]]; then
    python3 "$P1/scripts/audio_inputs.py" "$tree"
    python3 "$P1/scripts/tfa_inputs.py"
fi
if [[ $variant == audio ]]; then
    bash "$P1/scripts/build-playback.sh"
    install -m 0755 "$W/out/probes/av-playback" "$tree/bin/av-playback"
    if [[ ${P1_CATALOG:-0} == 1 ]]; then
        bash "$P1/scripts/build-catalog.sh"
        /usr/bin/codesign -d --entitlements - "$tree/bin/battery_test" 2>/dev/null | grep -q 'com.apple.springboard.opensensitiveurl'
        install -m 0755 "$W/out/probes/catalog" "$tree/bin/catalog"
        install -m 0644 "$P1/src/rc-catalog" "$tree/etc/rc.jobs"
        if [[ ${P1_IDS:-0} == 1 ]]; then
            install -m 0755 "$W/out/probes/init-catalog" "$tree/sbin/init"
            python3 "$P1/scripts/ids_bundle.py" --stage "$C/userland/$tree"
        fi
        if [[ ${P1_ACCOUNT_PANEL:-0} == 1 ]]; then
            install -m 0644 "$P1/src/rc-account" "$tree/etc/rc.jobs"
        fi
    fi
    if [[ ${P1_AV_MIC:-0} == 1 ]]; then
        bash "$P1/scripts/build-av-mic.sh"
        install -m 0755 "$W/out/probes/av-mic" "$tree/bin/av-mic"
        install -m 0644 "$P1/src/rc-av-mic" "$tree/etc/rc.jobs"
    fi
    if [[ ${P1_STREAM_TEST:-0} == 1 ]]; then
        bash "$P1/scripts/build-stream.sh"
        install -m 0755 "$W/out/probes/av-fixture/stream-test" "$tree/bin/stream-test"
        install -m 0644 "$W/out/probes/av-fixture"/p1-bars-{0,1}.mp4 "$tree/fw/"
        printf '%s\n' '/redwood/bin/stream-test &' >> "$tree/etc/rc.jobs"
        if [[ ${P1_NET_CHECK:-0} == 1 ]]; then
            bash "$P1/scripts/build-net-check.sh"
            install -m 0755 "$W/out/probes/net-check" "$tree/bin/net-check"
            printf '%s\n' '/redwood/bin/net-check &' >> "$tree/etc/rc.jobs"
        fi
    fi
fi
if [[ $variant == camera || $variant == combined || $variant == device || $variant == field || $variant == store || $variant == audio || $variant == settings || $variant == camcycle || $variant == camgesture ]]; then
    bash "$P1/scripts/build-probes.sh"
    test "$(shasum -a 256 "$W/private/camera/ofilm.table" | cut -d" " -f1)" = 51853fd2786133e689fd5f2c2d3da443ae70af915541f938bb7b45182b6dcae8
    install -m 0644 "$W/private/camera/ofilm.table" "$tree/fw/raphael-imx586.table"
    printf 'rear-only\n' > "$tree/fw/raphael-camera-rear-only"
    chmod 0644 "$tree/fw/raphael-camera-rear-only"
    test ! -e "$tree/fw/raphael-camera-front-ready"
    if [[ $variant != device && $variant != field && $variant != store && $variant != audio && $variant != settings && $variant != camcycle && $variant != camgesture ]]; then
        install -m 0755 "$W/out/probes/av-controls" "$tree/bin/av-controls"
        install -m 0755 "$W/out/probes/camera-count" "$tree/bin/camera-count"
    fi
    python3 "$P1/scripts/configure-radios.py" "$tree" --bt
fi
if [[ $variant == radio || $variant == combined || $variant == device || $variant == field || $variant == store || $variant == audio || $variant == settings || $variant == camcycle || $variant == camgesture ]]; then
    [[ $variant == combined || $variant == device || $variant == field || $variant == store || $variant == audio || $variant == settings || $variant == camcycle || $variant == camgesture ]] || bash "$P1/scripts/build-probes.sh"
    install -m 0755 "$W/out/probes/radio-state" "$tree/bin/radio-state"
    install -m 0755 "$W/out/probes/wlan-check" "$tree/bin/wlan-check"
    test "$(grep -c '^exec /sbin/launchd.ios$' "$tree/etc/rc")" = 1
    awk -v mode="$variant" '/^exec \/sbin\/launchd.ios$/{if(mode=="field" || mode=="store")print "/redwood/bin/data-check";print "/redwood/bin/wlan-check gate"} {print}' "$P1/src/rc-p1" > "$tree/etc/rc"
    chmod 0644 "$tree/etc/rc"
    python3 "$P1/scripts/mcfg.py" "$tree"
    python3 "$P1/scripts/configure-radios.py" "$tree" --bt --wifi
fi
case "${P1_GL_SURFACES:-0}" in
    0) ;;
    check|1)
        if [[ ${P1_GL_SURFACES} == check ]]; then
            [[ $image_variant == device && ${P1_LIFT_OBSERVER:-0} == 0 ]] || exit 2
            bash "$P1/scripts/build-gl-check.sh"
            install -m 0755 "$W/out/probes/gl-surfaces" "$tree/bin/gl-surfaces"
            install -m 0755 "$tree/lib/libhakios.gl.dylib" "$tree/lib/p1.original.gl.dylib"
            awk '/^exec \/sbin\/launchd.ios$/{print "/redwood/bin/gl-surfaces original";print "/redwood/bin/gl-surfaces candidate"} {print}' "$tree/etc/rc" > "$tree/etc/rc.new"
            mv "$tree/etc/rc.new" "$tree/etc/rc"
            chmod 0644 "$tree/etc/rc"
        fi
        bash "$P1/scripts/build-gl.sh" "$variant"
        install -m 0755 "$W/out/probes/libhakios.gl.dylib" "$tree/lib/libhakios.gl.dylib"
        if [[ ${P1_GL_DESKTOP:-0} == refresh ]]; then
            bash "$P1/scripts/build-gl.sh" refresh
            install -m 0755 "$W/out/probes/p1.refresh.gl.dylib" "$tree/lib/libhakios.gl.dylib"
        fi
        if [[ ${P1_GL_REFRESH:-0} == 1 ]]; then
            bash "$P1/scripts/build-gl-check.sh" gl-reuse
            bash "$P1/scripts/build-gl.sh" refresh
            install -m 0755 "$W/out/probes/gl-reuse" "$tree/bin/gl-reuse"
            install -m 0755 "$W/out/probes/p1.refresh.gl.dylib" "$tree/lib/p1.refresh.gl.dylib"
            awk '/^exec \/sbin\/launchd.ios$/{print "/redwood/bin/gl-reuse g7";print "/redwood/bin/gl-reuse refresh"} {print}' "$tree/etc/rc" > "$tree/etc/rc.new"
            mv "$tree/etc/rc.new" "$tree/etc/rc"
            chmod 0644 "$tree/etc/rc"
        fi
        ;;
    *) echo 'invalid EAGL diagnostic mode' >&2; exit 2 ;;
esac
if [[ $variant == device && ${P1_LIFT_OBSERVER:-0} == 1 ]]; then
    python3 "$P1/scripts/lift_inputs.py" "$tree/fw"
fi
if [[ ${P1_OEM_LIFT:-0} == 1 ]]; then
    python3 "$P1/scripts/oem_lift.py" prepare "$tree/fw"
fi
if [[ ${P1_FRONT_WAKE:-0} == 1 ]]; then
    python3 "$P1/scripts/front_wake.py" "$tree/fw"
fi
if [[ $variant == store || $variant == settings ]]; then
    install -m 0755 "$W/out/probes/device-name" "$tree/bin/device-name"
fi
if [[ $variant == camcycle || $variant == camgesture || ( ( $variant == store || $variant == audio || $image_variant == camfront ) && ${P1_CAMERA_TUNING:-0} == 1 ) ]]; then
    if [[ $variant == audio || $image_variant == camfront ]]; then
        bash "$P1/scripts/build-media.sh" store
    else
        bash "$P1/scripts/build-media.sh" "$variant"
    fi
    media_dir="$W/out/probes"
    if [[ ${P1_STORE_AV:-0} == 1 ]]; then media_dir="$media_dir/store-av"; fi
    install -m 0755 "$media_dir/libhakios.media.dylib" "$tree/lib/libhakios.media.dylib"
    python3 "$P1/scripts/camera_tuning.py" "$tree/fw"
fi
case "${P1_CAMERA_UI:-0}" in
    0) ;;
    1) [[ "$variant" == camcycle || "$variant" == camgesture || "$image_variant" == camfront ]] || exit 2
       bash "$P1/scripts/build-camera-health.sh" "$image_variant"
       install -m 0755 "$W/out/probes/libp1.camera-health.dylib" "$tree/lib/libp1.camera-health.dylib"
       printf '%s\n' '/redwood/lib/libp1.camera-health.dylib Camera' >> "$tree/etc/inject.conf" ;;
    *) echo 'unknown camera UI diagnostic' >&2; exit 2 ;;
esac
case "${P1_CAM_CLOCK:-0}" in
    0) ;;
    5|30|rapid) [[ "$variant" == camcycle && "${P1_CAMERA_UI:-0}" == 1 ]] || exit 2
          install -m 0755 "$W/out/probes/cam-clock" "$tree/bin/cam-clock"
          python3 "$P1/scripts/camera_cycles.py" timed "$P1_CAM_CLOCK" > "$tree/etc/rc.jobs" ;;
    *) echo 'unknown camera start time' >&2; exit 2 ;;
esac
if [[ $variant == camgesture ]]; then
    install -m 0755 "$W/out/probes/cam-gesture" "$tree/bin/cam-gesture"
    cmp "$tree/etc/rc.jobs" "$P1/src/rc-camgesture"
    /usr/bin/codesign -d --entitlements - "$tree/bin/battery_test" 2>/dev/null | grep -q 'com.apple.springboard.opensensitiveurl'
fi
if [[ $image_variant == camfront ]]; then
    install -m 0755 "$W/out/probes/guard-open" "$tree/bin/guard-open"
    install -m 0755 "$W/out/probes/cam-files" "$tree/bin/cam-files"
    if [[ ${P1_CAMERA_AVC:-0} == 1 ]]; then
        install -m 0755 "$W/out/probes/cam-decode" "$tree/bin/cam-decode"
        awk '/^\/redwood\/bin\/hello_dyn K20-P1-front-complete$/{print "/redwood/bin/cam-decode"} {print}' \
            "$P1/src/rc-camfront" > "$tree/etc/rc.jobs"
    fi
    python3 "$P1/scripts/front_preview.py" prepare "$tree/fw"
    python3 "$P1/scripts/front_preview.py" verify
elif [[ $image_variant == camwatch ]]; then
    # These binaries are inherited from the generic developer tree. The
    # passive profile has no use for them, even as dormant executables.
    rm "$tree/bin/rwtouch" "$tree/bin/battery_test"
    python3 "$P1/scripts/camera_watch.py" verify "$tree"
elif [[ $variant == camcycle ]]; then
    if [[ ${P1_UI_GUARD:-0} == 1 ]]; then
        install -m 0755 "$W/out/probes/guard-open" "$tree/bin/guard-open"
        python3 "$P1/scripts/camera_cycles.py" guarded > "$tree/etc/rc.jobs"
    fi
    /usr/bin/codesign -d --entitlements - "$tree/bin/battery_test" 2>/dev/null | grep -q 'com.apple.springboard.opensensitiveurl'
    python3 "$P1/scripts/camera_cycles.py" verify "$tree/etc/rc.jobs"
fi
if [[ ${P1_RADIO_PAGES:-0} == 1 ]]; then
    /usr/bin/codesign -d --entitlements - "$tree/bin/battery_test" 2>/dev/null | grep -q 'com.apple.springboard.opensensitiveurl'
    install -m 0755 "$W/out/probes/radio-open" "$tree/bin/radio-open"
    python3 "$P1/scripts/radio_pages.py" > "$tree/etc/rc.jobs"
fi
if [[ $variant == settings ]]; then
    /usr/bin/codesign -d --entitlements - "$tree/bin/battery_test" 2>/dev/null | grep -q 'com.apple.springboard.opensensitiveurl'
    python3 "$P1/scripts/settings_inputs.py" "$tree/etc/rc.jobs"
fi
if [[ ${P1_NCI_CLIENT:-0} == 1 ]]; then
    [[ $variant == device && $image_variant == device ]] || exit 2
    cmp "$P1/src/rc-device" "$tree/etc/rc.jobs"
    bash "$P1/scripts/build-nci-client.sh"
    install -m 0755 "$W/out/probes/p1-nci" "$tree/bin/p1-nci"
    printf '%s\n' '/redwood/bin/p1-nci &' >> "$tree/etc/rc.jobs"
fi
if [[ ${P1_CATALOG_STOCK:-0} == 1 ]]; then
    python3 "$P1/scripts/catalog_stock.py" --stage "$C/userland/$tree"
fi
if [[ ${P1_ACCOUNT_PANEL:-0} == 1 || ${P1_CATALOG_STOCK:-0} == 1 ]]; then
    python3 "$P1/scripts/catalog.py" --prepare "$C/userland/$tree"
fi
if [[ ${P1_STORE_AV:-0} == 1 ]]; then
    bash "$P1/scripts/build-capture-defaults.sh"
    install -m 0755 "$W/out/probes/libp1.capture-defaults.dylib" "$tree/lib/libp1.capture-defaults.dylib"
    install -m 0644 "$P1/licenses/OpenH264-2.7.0.txt" "$tree/etc/OpenH264-2.7.0.txt"
    printf '%s\n' '/redwood/lib/libp1.capture-defaults.dylib Camera' >> "$tree/etc/inject.conf"
fi
if [[ ${P1_SLPI:-0} == 1 ]]; then
    python3 "$P1/scripts/slpi_inputs.py" --stage "$C/userland/$tree"
    if [[ ${P1_SENSOR_FILES:-0} == 1 ]]; then
        python3 "$P1/scripts/sensor_files.py" --stage "$C/userland/$tree"
        if [[ ${P1_MOTION:-0} == 1 ]]; then
            if [[ ${P1_DSP_PAIR:-0} == 1 ]]; then
                python3 "$P1/scripts/audio_inputs.py" "$tree"
                python3 "$P1/scripts/tfa_inputs.py"
                bash "$P1/scripts/build-playback.sh"
                install -m 0755 "$W/out/probes/motion/av-playback" "$tree/bin/av-playback"
            fi
            bash "$P1/scripts/build-motion-user.sh"
            python3 "$P1/scripts/motion_inputs.py" --stage "$C/userland/$tree"
            if [[ ${P1_LIGHT:-0} == 1 ]]; then
                [[ $variant == device && ${P1_MOTION_REVISION:-0} == 160 && ${P1_DSP_PAIR:-0} == 1 ]] || exit 2
                bash "$P1/scripts/build-light.sh"
                if [[ ${P1_GNSS_CLIENT:-0} == 1 ]]; then bash "$P1/scripts/build-gnss-client.sh"; fi
                python3 "$P1/scripts/light_inputs.py" --stage "$C/userland/$tree"
            fi
        fi
    fi
fi
if [[ ${P1_STORE_MOTION:-0} == 1 ]]; then
    if [[ ${P1_STORE_SENSE:-0} == 1 ]]; then
        P1_MOTION_REVISION=176 bash "$P1/scripts/build-motion-user.sh"
        bash "$P1/scripts/build-store-light.sh"
    else
        P1_MOTION_REVISION=161 bash "$P1/scripts/build-motion-user.sh"
    fi
    python3 "$P1/scripts/store_motion.py" --stage "$C/userland/$tree"
fi
if [[ ${P1_ORBITS:-0} == 1 ]]; then
    [[ $variant == device && ${P1_LIGHT:-0} == 1 && ( ${P1_CORE_TEST:-0} == 1 || ${P1_QUIET_LOC:-0} == 1 ) && ${P1_DSP_PAIR:-0} == 1 ]] || exit 2
    python3 "$P1/scripts/loc_xtra.py" --stage
fi
bash "$P1/scripts/runtime-modes.sh" "$tree"
if [[ ${P1_SENSOR_FILES:-0} == 1 || ${P1_STORE_MOTION:-0} == 1 ]]; then umask 077; else umask 022; fi
image="$tree.apfs"
python3 ../tools/apfs/mkapfs.py -z --plain fw -o "$image" "redwood=$tree"
if [[ ${P1_SENSOR_FILES:-0} == 1 || ${P1_STORE_MOTION:-0} == 1 ]]; then chmod 0600 "$image"; fi
dest="$W/out/ios/root-$image_variant.apfs"
cp "$image" "$dest.new" && cmp "$image" "$dest.new" && mv "$dest.new" "$dest"
umask 077
python3 "$P1/scripts/verify-apfs.py" "root-$image_variant"
