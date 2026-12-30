/* ------------------------------------------------------------
author: "omarchy-studio synth prompt"
name: "g20sine"
Code generated with Faust 2.95.5 (https://faust.grame.fr)
Compilation options: -a /home/joshuawarren/src/omarchy-studio/.ai/squawk/worktrees/ed3f7d04-f64a-4d3e-9c0f-fdeca4ee5a2d/build/g20/arch-faust/usr/share/faust/clap/clap-arch.cpp -lang cpp -fpga-mem-th 4 -ct 1 -es 1 -mcd 16 -mdd 1024 -mdy 33 -uim -single -ftz 0
------------------------------------------------------------ */

#ifndef  __mydsp_H__
#define  __mydsp_H__

// Created by Facundo Franchino on 02/06/2025.

// this file implements a CLAP plugin backend by wrapping Faust's mydsp class.
// it acts as a bridge between Faust-generated DSP code and the CLAP plugin API.

// faust DSP and UI headers
#include <faust/dsp/dsp.h>
#include <faust/dsp/poly-dsp.h>
#include <faust/gui/GUI.h>
#include <faust/gui/MapUI.h>
#include <faust/gui/UI.h>
#include <faust/gui/meta.h>
#include <faust/gui/LatencyMeta.h>
#include <faust/midi/midi.h>  // faust midi types
#include "plugin_metadata.h"

// Unlocks the FAUST_INPUTS/FAUST_OUTPUTS block that `faust -uim` emits with the
// generated class below. Must precede <<includeclass>>.
#define FAUST_UIMACROS 1

// That block also declares a control-registration macro per widget. Only the
// arity constants are wanted here -- the UI is built through CLAPMapUI -- so
// they are defined empty, as minimal-static.cpp and csound.cpp do.
#define FAUST_ADDBUTTON(l, f)
#define FAUST_ADDCHECKBOX(l, f)
#define FAUST_ADDVERTICALSLIDER(l, f, i, a, b, s)
#define FAUST_ADDHORIZONTALSLIDER(l, f, i, a, b, s)
#define FAUST_ADDNUMENTRY(l, f, i, a, b, s)
#define FAUST_ADDVERTICALBARGRAPH(l, f, a, b)
#define FAUST_ADDHORIZONTALBARGRAPH(l, f, a, b)
#define FAUST_ADDSOUNDFILE(l, f, s)

// cpp logging
#include <iostream>
#include <vector>

// CLAP helpers and API headers
#include <clap/events.h>
#include <clap/ext/note-ports.h>  // CLAP note port extension
#include <clap/helpers/host-proxy.hh>
#include <clap/helpers/plugin.hh>

// include user Faust-generated class placeholder
#ifndef FAUSTFLOAT
#define FAUSTFLOAT float
#endif 

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <math.h>
#ifndef FAUST_INT_WRAP
#define FAUST_INT_WRAP
inline int faust_wrap_add(int a, int b) { return int((unsigned int)a + (unsigned int)b); }
inline int faust_wrap_sub(int a, int b) { return int((unsigned int)a - (unsigned int)b); }
inline int faust_wrap_mul(int a, int b) { return int((unsigned int)a * (unsigned int)b); }
#endif


#ifndef FAUSTCLASS 
#define FAUSTCLASS mydsp
#endif

#ifdef __APPLE__ 
#define exp10f __exp10f
#define exp10 __exp10
#endif

#if defined(_WIN32)
#define RESTRICT __restrict
#else
#define RESTRICT __restrict__
#endif

static float mydsp_faustpower2_f(float value_f) {
	return value_f * value_f;
}

struct mydsp : public dsp {
	
	FAUSTFLOAT fHslider0;
	FAUSTFLOAT fHslider1;
	int fSampleRate;
	float fConst0;
	FAUSTFLOAT fHslider2;
	float fRec0[2];
	float fRec1[2];
	float fRec2[2];
	float fRec3[2];
	
	mydsp() {
	}
	
	mydsp(const mydsp&) = default;
	
	virtual ~mydsp() = default;
	
	mydsp& operator=(const mydsp&) = default;
	
	void metadata(Meta* m) { 
		m->declare("author", "omarchy-studio synth prompt");
		m->declare("compile_options", "-a /home/joshuawarren/src/omarchy-studio/.ai/squawk/worktrees/ed3f7d04-f64a-4d3e-9c0f-fdeca4ee5a2d/build/g20/arch-faust/usr/share/faust/clap/clap-arch.cpp -lang cpp -fpga-mem-th 4 -ct 1 -es 1 -mcd 16 -mdd 1024 -mdy 33 -uim -single -ftz 0");
		m->declare("description", "lowpass at 2.5 khz with resonance 0.8");
		m->declare("filename", "g20sine.dsp");
		m->declare("filters.lib/_tanhalf:author", "Julius O. Smith III");
		m->declare("filters.lib/_tanhalf:license", "MIT");
		m->declare("filters.lib/name", "Faust Filters Library");
		m->declare("filters.lib/resonlp:author", "Julius O. Smith III");
		m->declare("filters.lib/resonlp:copyright", "Copyright (C) 2003-2019 by Julius O. Smith III <jos@ccrma.stanford.edu>");
		m->declare("filters.lib/resonlp:license", "LicenseRef-STK-4.3");
		m->declare("filters.lib/tf2s:author", "Julius O. Smith III");
		m->declare("filters.lib/tf2s:copyright", "Copyright (C) 2003-2019 by Julius O. Smith III <jos@ccrma.stanford.edu>");
		m->declare("filters.lib/tf2s:license", "LicenseRef-STK-4.3");
		m->declare("filters.lib/version", "1.13.7");
		m->declare("maths.lib/author", "GRAME");
		m->declare("maths.lib/copyright", "GRAME");
		m->declare("maths.lib/license", "LicenseRef-LGPL-2.1-or-later-with-Faust-exception");
		m->declare("maths.lib/name", "Faust Math Library");
		m->declare("maths.lib/version", "2.9.6");
		m->declare("name", "g20sine");
		m->declare("platform.lib/name", "Generic Platform Library");
		m->declare("platform.lib/version", "1.3.2");
	}

	virtual int getNumInputs() {
		return 2;
	}
	virtual int getNumOutputs() {
		return 2;
	}
	
	static void classInit(int) {
	}
	
	virtual void instanceConstants(int sample_rate) {
		fSampleRate = sample_rate;
		fConst0 = 3.1415927f / std::min<float>(1.92e+05f, std::max<float>(5e+01f, static_cast<float>(fSampleRate)));
	}
	
	virtual void instanceResetUserInterface() {
		fHslider0 = static_cast<FAUSTFLOAT>(1.0f);
		fHslider1 = static_cast<FAUSTFLOAT>(0.8f);
		fHslider2 = static_cast<FAUSTFLOAT>(2.5e+03f);
	}
	
	virtual void instanceClear() {
		for (int l0 = 0; l0 < 2; l0 = faust_wrap_add(l0, 1)) {
			fRec0[l0] = 0.0f;
		}
		for (int l1 = 0; l1 < 2; l1 = faust_wrap_add(l1, 1)) {
			fRec1[l1] = 0.0f;
		}
		for (int l2 = 0; l2 < 2; l2 = faust_wrap_add(l2, 1)) {
			fRec2[l2] = 0.0f;
		}
		for (int l3 = 0; l3 < 2; l3 = faust_wrap_add(l3, 1)) {
			fRec3[l3] = 0.0f;
		}
	}
	
	virtual void init(int sample_rate) {
		classInit(sample_rate);
		instanceInit(sample_rate);
	}
	
	virtual void instanceInit(int sample_rate) {
		instanceConstants(sample_rate);
		instanceResetUserInterface();
		instanceClear();
	}
	
	virtual mydsp* clone() {
		return new mydsp(*this);
	}
	
	virtual int getSampleRate() {
		return fSampleRate;
	}
	
	virtual void buildUserInterface(UI* ui_interface) {
		ui_interface->openVerticalBox("g20sine");
		ui_interface->addHorizontalSlider("lowpass_cutoff", &fHslider2, FAUSTFLOAT(2.5e+03f), FAUSTFLOAT(2e+01f), FAUSTFLOAT(2e+04f), FAUSTFLOAT(1.0f));
		ui_interface->addHorizontalSlider("lowpass_q", &fHslider1, FAUSTFLOAT(0.8f), FAUSTFLOAT(0.5f), FAUSTFLOAT(1e+01f), FAUSTFLOAT(0.01f));
		ui_interface->addHorizontalSlider("mix", &fHslider0, FAUSTFLOAT(1.0f), FAUSTFLOAT(0.0f), FAUSTFLOAT(1.0f), FAUSTFLOAT(0.01f));
		ui_interface->closeBox();
	}
	
	virtual void compute(int count, FAUSTFLOAT** RESTRICT inputs, FAUSTFLOAT** RESTRICT outputs) {
		FAUSTFLOAT* input0 = inputs[0];
		FAUSTFLOAT* input1 = inputs[1];
		FAUSTFLOAT* output0 = outputs[0];
		FAUSTFLOAT* output1 = outputs[1];
		float fSlow0 = static_cast<float>(fHslider0);
		float fSlow1 = 1.0f - fSlow0;
		float fSlow2 = 1.0f / static_cast<float>(fHslider1);
		float fSlow3 = std::max<float>(std::fabs(fSlow2), 1.0f);
		float fSlow4 = 1.0f / mydsp_faustpower2_f(fSlow3);
		float fSlow5 = std::tan(std::max<float>(0.0f, std::min<float>(fConst0 * static_cast<float>(fHslider2), 1.5676547f)));
		float fSlow6 = fSlow3 * fSlow5;
		float fSlow7 = fSlow6 * std::min<float>(3.4028235e+38f, 1.0f / (fSlow5 * (fSlow2 + fSlow5) + 1.0f));
		float fSlow8 = 1.0f / fSlow3;
		for (int i0 = 0; i0 < count; i0 = faust_wrap_add(i0, 1)) {
			float fTemp0 = static_cast<float>(input0[i0]);
			float fTemp1 = fRec0[1] + fSlow7 * (fTemp0 - fSlow8 * (fSlow2 * fRec0[1] + fSlow8 * (fSlow6 * fRec0[1] + fRec1[1])));
			fRec0[0] = 2.0f * fTemp1 - fRec0[1];
			float fTemp2 = fRec1[1] + fSlow6 * fTemp1;
			fRec1[0] = 2.0f * fTemp2 - fRec1[1];
			float fTemp3 = fSlow4 * fTemp2;
			output0[i0] = static_cast<FAUSTFLOAT>(fSlow1 * fTemp0 + fSlow0 * ((std::fabs(fTemp3) < 1e-15f) ? 0.0f : fTemp3));
			float fTemp4 = static_cast<float>(input1[i0]);
			float fTemp5 = fRec2[1] + fSlow7 * (fTemp4 - fSlow8 * (fSlow2 * fRec2[1] + fSlow8 * (fSlow6 * fRec2[1] + fRec3[1])));
			fRec2[0] = 2.0f * fTemp5 - fRec2[1];
			float fTemp6 = fRec3[1] + fSlow6 * fTemp5;
			fRec3[0] = 2.0f * fTemp6 - fRec3[1];
			float fTemp7 = fSlow4 * fTemp6;
			output1[i0] = static_cast<FAUSTFLOAT>(fSlow1 * fTemp4 + fSlow0 * ((std::fabs(fTemp7) < 1e-15f) ? 0.0f : fTemp7));
			fRec0[1] = fRec0[0];
			fRec1[1] = fRec1[0];
			fRec2[1] = fRec2[0];
			fRec3[1] = fRec3[0];
		}
	}

};

#ifdef FAUST_UIMACROS
	
	#define FAUST_FILE_NAME "g20sine.dsp"
	#define FAUST_CLASS_NAME "mydsp"
	#define FAUST_COMPILATION_OPIONS "-a /home/joshuawarren/src/omarchy-studio/.ai/squawk/worktrees/ed3f7d04-f64a-4d3e-9c0f-fdeca4ee5a2d/build/g20/arch-faust/usr/share/faust/clap/clap-arch.cpp -lang cpp -fpga-mem-th 4 -ct 1 -es 1 -mcd 16 -mdd 1024 -mdy 33 -uim -single -ftz 0"
	#define FAUST_INPUTS 2
	#define FAUST_OUTPUTS 2
	#define FAUST_ACTIVES 3
	#define FAUST_PASSIVES 0
	#define FAUST_SOUNDFILES 0

	FAUST_ADDHORIZONTALSLIDER("lowpass_cutoff", fHslider2, 2.5e+03f, 2e+01f, 2e+04f, 1.0f);
	FAUST_ADDHORIZONTALSLIDER("lowpass_q", fHslider1, 0.8f, 0.5f, 1e+01f, 0.01f);
	FAUST_ADDHORIZONTALSLIDER("mix", fHslider0, 1.0f, 0.0f, 1.0f, 0.01f);

	#define FAUST_LIST_ACTIVES(p) \
		p(HORIZONTALSLIDER, lowpass_cutoff, "lowpass_cutoff", fHslider2, 2.5e+03f, 2e+01f, 2e+04f, 1.0f) \
		p(HORIZONTALSLIDER, lowpass_q, "lowpass_q", fHslider1, 0.8f, 0.5f, 1e+01f, 0.01f) \
		p(HORIZONTALSLIDER, mix, "mix", fHslider0, 1.0f, 0.0f, 1.0f, 0.01f) \

	#define FAUST_LIST_PASSIVES(p) \

#endif

// custom UI class inheriting Faust's MapUI to store parameter metadata
struct CLAPMapUI : public MapUI {

    // One entry per host-visible parameter, in DSP declaration order.
    //
    // MapUI's own index space cannot be reused for this. It walks
    // fPathZoneMap, a std::map, so its indices follow the *alphabetical* order
    // of the paths, and it includes bargraphs. Indexing metadata separately
    // from names therefore mismatches them as soon as the DSP has more than one
    // control, and the host ends up automating one parameter with another
    // one's range.
    //
    // Keeping path, zone and range together in one ordered vector makes that
    // impossible by construction: every accessor below reads a single entry.
    struct ParamMeta {
        std::string path;
        FAUSTFLOAT* zone;
        FAUSTFLOAT  min;
        FAUSTFLOAT  max;
        FAUSTFLOAT  init;
    };

    std::vector<ParamMeta> fParams;

    // The path is read back from MapUI rather than rebuilt, so the two always
    // agree on what a control is called. Called once per control at init.
    void trackParam(FAUSTFLOAT* zone, FAUSTFLOAT min, FAUSTFLOAT max, FAUSTFLOAT init)
    {
        fParams.push_back({MapUI::getParamAddress(zone), zone, min, max, init});
    }

    // overridden Faust UI methods to track parameters as they are created
    void addButton(const char* label, FAUSTFLOAT* zone) override
    {
        MapUI::addButton(label, zone);
        trackParam(zone, 0, 1, 0);
    }

    void addCheckButton(const char* label, FAUSTFLOAT* zone) override
    {
        MapUI::addCheckButton(label, zone);
        trackParam(zone, 0, 1, 0);
    }

    void addVerticalSlider(const char* label, FAUSTFLOAT* zone, FAUSTFLOAT init, FAUSTFLOAT min,
                           FAUSTFLOAT max, FAUSTFLOAT step) override
    {
        MapUI::addVerticalSlider(label, zone, init, min, max, step);
        trackParam(zone, min, max, init);
    }

    void addHorizontalSlider(const char* label, FAUSTFLOAT* zone, FAUSTFLOAT init, FAUSTFLOAT min,
                             FAUSTFLOAT max, FAUSTFLOAT step) override
    {
        MapUI::addHorizontalSlider(label, zone, init, min, max, step);
        trackParam(zone, min, max, init);
    }

    void addNumEntry(const char* label, FAUSTFLOAT* zone, FAUSTFLOAT init, FAUSTFLOAT min,
                     FAUSTFLOAT max, FAUSTFLOAT step) override
    {
        MapUI::addNumEntry(label, zone, init, min, max, step);
        trackParam(zone, min, max, init);
    }

    // Bargraphs are deliberately not tracked: they are DSP outputs, which a
    // host must not be offered as automatable parameters. They stay in MapUI
    // so that value queries by path keep working.

    // box-related methods simply forward to base class (no extra handling)
    void openTabBox(const char* label) override { MapUI::openTabBox(label); }
    void openHorizontalBox(const char* label) override { MapUI::openHorizontalBox(label); }
    void openVerticalBox(const char* label) override { MapUI::openVerticalBox(label); }
    void closeBox() override { MapUI::closeBox(); }

    // accessors for parameters count and metadata. These hide the MapUI
    // versions on purpose: the plugin holds a CLAPMapUI and must see this
    // index space, not MapUI's.
    int getParamsCount() const { return int(fParams.size()); }

    bool validIndex(int index) const { return index >= 0 && index < int(fParams.size()); }

    std::string getParamShortname(int index) const
    {
        if (!validIndex(index)) {
            return "";
        }
        const std::string& full = fParams[index].path;
        if (full.empty() || full == "/") {
            return "param" + std::to_string(index);
        }
        size_t slash = full.find_last_of('/');
        return (slash != std::string::npos) ? full.substr(slash + 1) : full;
    }

    FAUSTFLOAT getParamMin(int index) const { return validIndex(index) ? fParams[index].min : 0.f; }

    FAUSTFLOAT getParamMax(int index) const { return validIndex(index) ? fParams[index].max : 1.f; }

    // access initial/default parameter value and the zone pointer
    FAUSTFLOAT getParamInit(int index) const
    {
        return validIndex(index) ? fParams[index].init : 0.5f;
    }

    FAUSTFLOAT* getParamZone(int index) const
    {
        return validIndex(index) ? fParams[index].zone : nullptr;
    }

    // set or get parameter value by index directly via zone pointer
    void setParamValue(int index, FAUSTFLOAT val)
    {
        auto zone = getParamZone(index);
        if (zone) {
            *zone = val;
        }
    }

    FAUSTFLOAT getParamValue(int index) const
    {
        auto zone = getParamZone(index);
        return zone ? *zone : 0.f;
    }

    // return the unique parameter address (path)
    std::string getParamAddress(int index) const
    {
        return validIndex(index) ? fParams[index].path : "";
    }

    // A host is free to send a value outside the control's range. Faust code
    // may index a table or drive a filter coefficient with it, so it is clamped
    // before it ever reaches a DSP zone.
    FAUSTFLOAT clampToRange(int index, FAUSTFLOAT value) const
    {
        if (!validIndex(index)) {
            return value;
        }
        const ParamMeta& p = fParams[index];
        return (value < p.min) ? p.min : ((value > p.max) ? p.max : value);
    }
};

// forward declaration for Plugin class
class APlugin;

// base class alias for simplified CLAP plugin inheritance
using Base = clap::helpers::Plugin<clap::helpers::MisbehaviourHandler::Terminate,
                                   clap::helpers::CheckingLevel::Minimal>;

// What kind of plugin this is, from the host's point of view.
//
// A DSP with no audio input is an instrument. Announcing audio-effect for
// everything, as this did, files a synthesiser away with the reverbs: REAPER
// records the kind in its plugin cache, so the instrument never shows up where
// a musician looks for one.
//
// FAUST_INPUTS comes from the `-uim` macros, which faust2clap asks for; the
// #ifdef keeps the file usable with a hand-written faust command line that
// omits it, falling back to the conservative answer.
#if defined(FAUST_INPUTS) && FAUST_INPUTS == 0
#if defined(FAUST_IS_POLYPHONIC) && FAUST_IS_POLYPHONIC == 1
static const char* gain_features[] = {CLAP_PLUGIN_FEATURE_INSTRUMENT,
                                      CLAP_PLUGIN_FEATURE_SYNTHESIZER, nullptr};
#else
static const char* gain_features[] = {CLAP_PLUGIN_FEATURE_INSTRUMENT, nullptr};
#endif
#else
static const char* gain_features[] = {CLAP_PLUGIN_FEATURE_AUDIO_EFFECT, nullptr};
#endif

// plugin descriptor structure describing metadata to the host.
//
// Initialised by position, in the field order of clap_plugin_descriptor_t,
// which the CLAP 1.x ABI freezes. Designated initializers would read better,
// but they are C++20: the plugin is built as C++17, where GCC and Clang accept
// them as an extension and MSVC rejects them.
constexpr static clap_plugin_descriptor_t gain_desc = {
    CLAP_VERSION_INIT,         // clap_version
    FAUST_PLUGIN_ID,           // id
    FAUST_PLUGIN_NAME,         // name
    FAUST_PLUGIN_VENDOR,       // vendor
    "https://faust.grame.fr",  // url
    "",                        // manual_url
    "",                        // support_url
    FAUST_PLUGIN_VERSION,      // version
    FAUST_PLUGIN_DESCRIPTION,  // description
    gain_features              // features
};

// the main plugin class implementing CLAP plugin behaviour
class APlugin final : public Base {
   public:
    // Set in init(), before the host queries any extension. They must not be
    // guessed: audioPortsInfo() runs at instantiation, and announcing a channel
    // count the DSP does not have makes the host allocate buffers process()
    // then rejects.
    int fNumInputs  = 0;
    int fNumOutputs = 0;
    // The DSP being played, whatever its shape: a bare mydsp, or a mydsp_poly
    // wrapping one. init/compute/getNumInputs are virtual, so everything except
    // note handling works through this pointer alone.
    dsp* fDSP = nullptr;

    CLAPMapUI     fUI;
    bool          fIsPolyphonic = false;  // determines if midi/note handling is enabled
    MidiUI*       fMidiUI       = nullptr;
    midi_handler* fMidiHandler  = nullptr;
    // The latency declared in the DSP metadata, and what it is at the current sample rate
    LatencyMeta fLatency;
    uint32_t    fLatencyFrames = 0;
    // The channel arrays handed to compute(). Sized once in init(), so that
    // process() does not allocate; a variable-length array on the stack would
    // not either, but it is not C++ and MSVC rejects it. Each holds at least
    // one element, since a synthesiser legitimately has no input.
    std::vector<FAUSTFLOAT*> fInputs;
    std::vector<FAUSTFLOAT*> fOutputs;

    // constructor initialises base class with descriptor and host pointers
    APlugin(const clap_plugin_descriptor_t* desc, const clap_host_t* host) : Base(desc, host) {}

    // Order matters. MidiUI deregisters itself from the handler on destruction,
    // so it has to go first; MidiUI does not own the handler. mydsp_poly owns
    // and deletes the voice it was given, so deleting fDSP is enough in both
    // modes. Without this, every plugin a user added and removed leaked its DSP
    // -- sixteen voices at a time for a polyphonic instrument.
    ~APlugin()
    {
        delete fMidiUI;
        delete fMidiHandler;
        delete fDSP;
    }

    bool init() noexcept override
    {
// Check if FAUST_IS_POLYPHONIC is defined and set to 1
#ifdef FAUST_IS_POLYPHONIC
        fIsPolyphonic = (FAUST_IS_POLYPHONIC == 1);
#else
        fIsPolyphonic = false;  // Default to mono for effects
#endif

        if (fIsPolyphonic) {
            // create polyphonic wrapper and build UI linked to CLAPMapUI.
            // Voice count comes from plugin_metadata.h, which faust2clap
            // generates from -nvoices or the DSP's own `declare nvoices`.
            // mydsp_poly takes ownership of the voice it is given.
            fDSP = new mydsp_poly(new mydsp(), FAUST_NVOICES, true, true);
        } else {
            // A monophonic DSP gets raw MIDI instead: notes are meaningless
            // without voices, but controllers still map to its parameters.
            fDSP         = new mydsp();
            fMidiHandler = new midi_handler();
            fMidiUI      = new MidiUI(fMidiHandler);
            fDSP->buildUserInterface(fMidiUI);
        }
        // Common to both: the parameter map the host drives through. In the
        // monophonic case it must come after MidiUI, so that a control the DSP
        // declares for MIDI is registered there first.
        fDSP->buildUserInterface(&fUI);
        GUI::updateAllGuis();

        // Read the arity now: the host asks audioPortsInfo() before activate().
        fNumInputs  = fDSP->getNumInputs();
        fNumOutputs = fDSP->getNumOutputs();
        fInputs.assign(size_t(fNumInputs > 0 ? fNumInputs : 1), nullptr);
        fOutputs.assign(size_t(fNumOutputs > 0 ? fNumOutputs : 1), nullptr);
        fDSP->metadata(&fLatency);
        return true;
    }

    // activate plugin and initialise DSP with sample rate
    bool activate(double sampleRate, uint32_t, uint32_t) noexcept override
    {
        fDSP->init(sampleRate);
        // A latency in seconds depends on the sample rate, and CLAP only lets it
        // change while the plugin is being activated
        const uint32_t latency = fLatency.getFrames(sampleRate);
        if (latency != fLatencyFrames) {
            fLatencyFrames = latency;
            if (_host.canUseLatency()) {
                _host.latencyChanged();
            }
        }
        return true;
    }

    // apply parameter event if valid and within range
    bool applyParamEventIfValid(const clap_event_header_t* hdr)
    {
        if (!hdr || hdr->space_id != CLAP_CORE_EVENT_SPACE_ID ||
            hdr->type != CLAP_EVENT_PARAM_VALUE) {
            return false;
        }

        const auto*    ev         = reinterpret_cast<const clap_event_param_value_t*>(hdr);
        const uint32_t paramCount = uint32_t(fUI.getParamsCount());
        if (ev->param_id >= paramCount) {
            return false;
        }

        const int index = int(ev->param_id);
        fUI.setParamValue(index, fUI.clampToRange(index, FAUSTFLOAT(ev->value)));
        return true;
    }

    // CLAP gives note velocity as a double in 0..1; dsp_poly speaks MIDI and
    // wants an integer in 0..127. Passing the double through truncates every
    // velocity below 1.0 to zero, which silences the voice.
    static int midiVelocity(double velocity)
    {
        int value = int(velocity * 127.0 + 0.5);
        return (value < 0) ? 0 : ((value > 127) ? 127 : value);
    }

    // handle MIDI events in polyphonic mode by forwarding to Faust DSP
    void handlePolyMIDIEvent(const clap_event_header_t* hdr)
    {
        // Only reached when fIsPolyphonic, so fDSP is a mydsp_poly. This is the
        // one place needing more than the dsp interface: note handling comes
        // from dsp_poly, not dsp.
        dsp_poly* poly = static_cast<dsp_poly*>(fDSP);
        switch (hdr->type) {
            case CLAP_EVENT_NOTE_ON: {
                auto* ev = reinterpret_cast<const clap_event_note_t*>(hdr);
                poly->keyOn(ev->channel, ev->key, midiVelocity(ev->velocity));
                break;
            }
            case CLAP_EVENT_NOTE_OFF: {
                auto* ev = reinterpret_cast<const clap_event_note_t*>(hdr);
                poly->keyOff(ev->channel, ev->key, midiVelocity(ev->velocity));
                break;
            }
            case CLAP_EVENT_MIDI: {
                auto*   ev      = reinterpret_cast<const clap_event_midi_t*>(hdr);
                uint8_t status  = ev->data[0] & 0xF0;
                uint8_t channel = ev->data[0] & 0x0F;
                uint8_t data1   = ev->data[1];
                uint8_t data2   = ev->data[2];

                switch (status) {
                    case 0x90:
                        poly->keyOn(channel, data1, data2);
                        break;
                    case 0x80:
                        poly->keyOff(channel, data1, data2);
                        break;
                    case 0xB0:
                        poly->ctrlChange(channel, data1, data2);
                        break;
                    case 0xE0:
                        poly->pitchWheel(channel, (data2 << 7) | data1);
                        break;
                }
                break;
            }
        }
    }

    // handle MIDI events in non-polyphonic DSP mode.
    // Assumes fMidiHandler and hdr are valid and hdr->space_id == CLAP_CORE_EVENT_SPACE_ID
    void handleDSPMIDIEvent(const clap_event_header_t* hdr)
    {
        switch (hdr->type) {
            case CLAP_EVENT_MIDI: {
                auto* ev      = reinterpret_cast<const clap_event_midi_t*>(hdr);
                int   type    = ev->data[0] & 0xF0;
                int   channel = ev->data[0] & 0x0F;
                int   data1   = ev->data[1];
                int   data2   = ev->data[2];
                fMidiHandler->handleData2(0.0, type, channel, data1, data2);
                break;
            }
            default:
                break;
        }
    }

    // Route one event to the handler for the current mode. Both callers --
    // process() and paramsFlush() -- need exactly this, and having the test in
    // one place is what keeps them from drifting apart.
    void handleMIDIEvent(const clap_event_header_t* hdr)
    {
        if (fIsPolyphonic) {
            handlePolyMIDIEvent(hdr);
        } else {
            handleDSPMIDIEvent(hdr);
        }
    }

    // provide CLAP extensions this plugin supports
    const void* get_extension(const char* id) noexcept
    {
        if (std::strcmp(id, CLAP_EXT_NOTE_PORTS) == 0) {
            return (const clap_plugin_note_ports_t*)this;
        }
        if (std::strcmp(id, CLAP_EXT_STATE) == 0) {
            return (const clap_plugin_state_t*)this;
        }
        if (std::strcmp(id, CLAP_EXT_PARAMS) == 0) {
            return (const clap_plugin_params_t*)this;
        }
        return nullptr;
    }
    // main processing method called by host each audio block
    clap_process_status process(const clap_process_t* process) noexcept override
    {
        // Sanity checks on the audio buffers. Only the output side is required:
        // a synthesiser has no audio input, so a host is right to pass it no
        // input port at all, and demanding one silences every instrument.
        if (process->audio_outputs_count < 1) {
            return CLAP_PROCESS_ERROR;
        }
        const auto& outBuffer = process->audio_outputs[0];
        if (outBuffer.channel_count < fNumOutputs) {
            return CLAP_PROCESS_ERROR;
        }

        const clap_audio_buffer_t* inBuffer =
            (process->audio_inputs_count > 0) ? &process->audio_inputs[0] : nullptr;
        if (fNumInputs > 0 && (!inBuffer || inBuffer->channel_count < fNumInputs)) {
            return CLAP_PROCESS_ERROR;
        }

        // process incoming parameter and MIDI events
        if (process->in_events) {
            for (uint32_t i = 0, N = process->in_events->size(process->in_events); i < N; ++i) {
                const clap_event_header_t* hdr = process->in_events->get(process->in_events, i);
                applyParamEventIfValid(hdr);
                handleMIDIEvent(hdr);
            }
        }

        // CLAP fills exactly one of data32/data64 and leaves the other null.
        // Only 32-bit is claimed (no CLAP_AUDIO_PORT_SUPPORTS_64BITS flag), so
        // a null data32 means the host ignored that and the block cannot be
        // processed — better a silent block than a null dereference.
        if ((fNumInputs > 0 && !inBuffer->data32) || (fNumOutputs > 0 && !outBuffer.data32)) {
            return CLAP_PROCESS_ERROR;
        }

        for (int i = 0; i < fNumInputs; ++i) {
            fInputs[i] = inBuffer->data32[i];
        }
        for (int i = 0; i < fNumOutputs; ++i) {
            fOutputs[i] = outBuffer.data32[i];
        }

        // compute audio block
        fDSP->compute(process->frames_count, fInputs.data(), fOutputs.data());

        return CLAP_PROCESS_CONTINUE;
    }

    // implement note ports extension, always 1 input port
    bool     implementsNotePorts() const noexcept override { return true; }
    uint32_t notePortsCount(bool isInput) const noexcept override { return isInput ? 1 : 0; }

    bool notePortsInfo(uint32_t index, bool isInput,
                       clap_note_port_info_t* info) const noexcept override
    {
        if (!isInput || index != 0) {
            return false;
        }
        std::memset(info, 0, sizeof(*info));
        info->id = index;
        std::snprintf(info->name, CLAP_NAME_SIZE, "MIDI In");
        info->supported_dialects = CLAP_NOTE_DIALECT_CLAP | CLAP_NOTE_DIALECT_MIDI;
        info->preferred_dialect  = CLAP_NOTE_DIALECT_CLAP;
        return true;
    }

    // implement state extension to save and restore parameter values
    bool implementsState() const noexcept override { return true; }

    // clap_ostream/clap_istream are allowed to transfer fewer bytes than asked
    // for; the contract is to loop until done. Treating a short transfer as
    // success is how a saved session silently loses its tail.
    static bool writeAll(const clap_ostream_t* stream, const void* data, size_t size)
    {
        const char* bytes = static_cast<const char*>(data);
        while (size > 0) {
            int64_t written = stream->write(stream, bytes, size);
            if (written <= 0) {
                return false;
            }
            bytes += written;
            size -= size_t(written);
        }
        return true;
    }

    static bool readAll(const clap_istream_t* stream, void* data, size_t size)
    {
        char* bytes = static_cast<char*>(data);
        while (size > 0) {
            int64_t got = stream->read(stream, bytes, size);
            if (got <= 0) {  // 0 is end of stream, -1 an error; both are short
                return false;
            }
            bytes += got;
            size -= size_t(got);
        }
        return true;
    }

    bool stateSave(const clap_ostream_t* stream) noexcept override
    {
        if (!stream || !stream->write) {
            return false;
        }
        // The format is a count followed by that many floats, in the DSP's own
        // parameter order. It is deliberately tied to this build: the count
        // check on load is what stops a state saved by another DSP from being
        // applied to this one.
        const uint32_t paramCount = uint32_t(fUI.getParamsCount());
        if (!writeAll(stream, &paramCount, sizeof(paramCount))) {
            return false;
        }
        for (uint32_t i = 0; i < paramCount; ++i) {
            float v = float(fUI.getParamValue(int(i)));
            if (!writeAll(stream, &v, sizeof(v))) {
                return false;
            }
        }
        return true;
    }

    bool stateLoad(const clap_istream_t* stream) noexcept override
    {
        if (!stream || !stream->read) {
            return false;
        }
        uint32_t paramCount = 0;
        if (!readAll(stream, &paramCount, sizeof(paramCount))) {
            return false;
        }
        if (paramCount != uint32_t(fUI.getParamsCount())) {
            return false;
        }

        for (uint32_t i = 0; i < paramCount; ++i) {
            float v = 0.f;
            if (!readAll(stream, &v, sizeof(v))) {
                return false;
            }
            const int index = int(i);
            fUI.setParamValue(index, fUI.clampToRange(index, FAUSTFLOAT(v)));
        }

        // Values only: the parameter list of a static plugin cannot change, and
        // CLAP_PARAM_RESCAN_ALL is illegal while the plugin is active, so a
        // running host is entitled to ignore the whole request.
        if (_host.canUseParams()) {
            _host.paramsRescan(CLAP_PARAM_RESCAN_VALUES);
            _host.paramsRequestFlush();
        }

        return true;
    }

    // implement parameter extension methods
    bool     implementsParams() const noexcept override { return true; }
    uint32_t paramsCount() const noexcept override
    {
        return static_cast<uint32_t>(fUI.getParamsCount());
    }

    bool paramsInfo(uint32_t index, clap_param_info_t* info) const noexcept override
    {
        if (index >= uint32_t(fUI.getParamsCount())) {
            return false;
        }

        std::memset(info, 0, sizeof(*info));
        info->id = index;

        // getParamShortname() already returns the last path segment; stripping
        // slashes again here could only ever be a no-op.
        std::string paramName = fUI.getParamShortname(int(index));
        if (paramName.empty()) {
            paramName = "param" + std::to_string(index);
        }
        std::snprintf(info->name, CLAP_NAME_SIZE, "%s", paramName.c_str());

        info->min_value     = fUI.getParamMin(int(index));
        info->max_value     = fUI.getParamMax(int(index));
        info->default_value = fUI.getParamInit(int(index));
        info->flags         = CLAP_PARAM_IS_AUTOMATABLE;

        std::strncpy(info->module, "Main", sizeof(info->module));
        info->module[sizeof(info->module) - 1] = '\0';

        return true;
    }

    // return parameter value by ID
    bool paramsValue(clap_id id, double* value) noexcept override
    {
        if (!value || id >= (clap_id)fUI.getParamsCount()) {
            return false;
        }
        *value = fUI.getParamValue(id);
        return true;
    }

    // convert text to parameter value (string to double)
    bool paramsTextToValue(clap_id id, const char* text, double* outValue) noexcept override
    {
        if (!text || !outValue || id >= (clap_id)fUI.getParamsCount()) {
            return false;
        }
        try {
            const int index = int(id);
            *outValue       = fUI.clampToRange(index, FAUSTFLOAT(std::stod(text)));
            return true;
        } catch (...) {
            return false;
        }
    }

    // convert parameter value to text representation
    bool paramsValueToText(clap_id id, double value, char* outBuffer,
                           uint32_t bufferSize) noexcept override
    {
        if (!outBuffer || bufferSize == 0 || id >= (clap_id)fUI.getParamsCount()) {
            return false;
        }
        // %g rather than a fixed three decimals: a frequency reads as "440",
        // not "440.000", and a small gain keeps its precision.
        std::snprintf(outBuffer, bufferSize, "%.4g", value);
        return true;
    }

    // flush pending parameter and MIDI events in the event queue
    void paramsFlush(const clap_input_events_t* in, const clap_output_events_t*) noexcept override
    {
        if (!in) {
            return;
        }

        // iterate over all incoming events
        for (uint32_t i = 0; i < in->size(in); ++i) {
            const clap_event_header_t* hdr = in->get(in, i);
            if (!hdr) {
                continue;
            }

            // apply parameter changes if the event is valid
            applyParamEventIfValid(hdr);

            // route MIDI events according to polyphony mode
            handleMIDIEvent(hdr);
        }
    }

    // Only offered when the DSP declares a latency: without the extension, the
    // host assumes none
    bool     implementsLatency() const noexcept override { return fLatency.isDeclared(); }
    uint32_t latencyGet() const noexcept override { return fLatencyFrames; }

    // indicate support for audio ports
    bool implementsAudioPorts() const noexcept override { return true; }

    // A DSP with no audio inputs is an instrument and has no input port. The
    // alternative, a port padded to one channel, describes an input the DSP
    // never reads; CLAP has no valid way to spell a zero-channel port, so the
    // port itself has to go.
    uint32_t audioPortsCount(bool isInput) const noexcept override
    {
        if (isInput) {
            return fNumInputs > 0 ? 1 : 0;
        }
        return fNumOutputs > 0 ? 1 : 0;
    }

    // provide information about audio ports to host
    bool audioPortsInfo(uint32_t index, bool isInput,
                        clap_audio_port_info_t* info) const noexcept override
    {
        if (index != 0 || !info) {
            return false;
        }
        std::memset(info, 0, sizeof(*info));
        info->id = index;
        std::snprintf(info->name, CLAP_NAME_SIZE, "%s", isInput ? "Input" : "Output");

        // No padding: audioPortsCount() already hid the port when the DSP has
        // no channels on that side, so the count here is the real arity.
        info->channel_count = isInput ? fNumInputs : fNumOutputs;

        info->flags = CLAP_AUDIO_PORT_IS_MAIN;

        // In-place processing means the host may hand the same memory as input
        // and output. That is only sound when both ports are the same width;
        // pairing a 4-in port with an 8-out one (fourSourcesToOcto) would let
        // the host alias buffers of different sizes.
        info->in_place_pair = (fNumInputs == fNumOutputs) ? 0 : CLAP_INVALID_ID;
        return true;
    }

    // expose base class method to retrieve underlying CLAP plugin pointer
    using Base::clapPlugin;
    static const clap_plugin_t* create(const clap_host_t* host)
    {
        return (new APlugin(&gain_desc, host))->clapPlugin();
    }
};

// return total number of plugins provided by this factory
static uint32_t plugin_count(const clap_plugin_factory_t*)
{
    return 1;
}

// return plugin descriptor for given index; only one plugin here
static const clap_plugin_descriptor_t* plugin_desc(const clap_plugin_factory_t*, uint32_t index)
{
    return (index == 0) ? &gain_desc : nullptr;
}

// factory method to create new plugin instance
static const clap_plugin_t* plugin_create(const clap_plugin_factory_t*, const clap_host_t* host,
                                          const char* plugin_id)
{
    if (std::strcmp(plugin_id, gain_desc.id) == 0) {
        return APlugin::create(host);
    }
    return nullptr;
}

// single plugin factory structure describing factory callbacks, initialised
// by position for the same reason as gain_desc
constexpr static clap_plugin_factory_t gain_factory = {
    plugin_count,   // get_plugin_count
    plugin_desc,    // get_plugin_descriptor
    plugin_create   // create_plugin
};

// entry point initialisation and deinitialisation
static bool entry_init(const char*)
{
    return true;
}
static void entry_deinit()
{
}

// C linkage block exporting the CLAP factory to the host
extern "C" {

// retrieve the requested factory by its ID string
CLAP_EXPORT const void* clap_get_factory(const char* factory_id)
{
    if (std::strcmp(factory_id, CLAP_PLUGIN_FACTORY_ID) == 0) {
        return &gain_factory;
    }
    return nullptr;
}

// define the CLAP plugin entry point structure. 'extern' repeats what
// clap/entry.h already declares: a const at namespace scope is otherwise
// internal, and MinGW's GCC checks dllexport before it merges the two
// declarations, so it refuses to export the symbol without it.
CLAP_EXPORT extern const clap_plugin_entry_t clap_entry = {CLAP_VERSION_INIT, entry_init,
                                                           entry_deinit, clap_get_factory};
}

#endif
