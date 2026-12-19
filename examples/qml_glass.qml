import QtQuick
import Borosilicate 1.0

// The QML module: the same backdrop with the CPU `Glass` item and the GPU `GlassEffect` ShaderEffect.
Item {
	id: scene
	property bool useGpu: false
	width: 900; height: 560

	// the picture behind the glass
	Item {
		id: backdrop
		anchors.fill: parent
		Rectangle {
			anchors.fill: parent
			gradient: Gradient {
				GradientStop { position: 0.0; color: "#0b1030" }
				GradientStop { position: 0.55; color: "#33206b" }
				GradientStop { position: 1.0; color: "#0f3b5c" }
			}
		}
		Rectangle { x: 90; y: 80; width: 220; height: 220; radius: 110; color: "#ccff4fa0" }
		Rectangle { x: 520; y: 70; width: 200; height: 200; radius: 100; color: "#993fb5ff" }
		Rectangle { x: 380; y: 300; width: 260; height: 200; radius: 100; color: "#9926e0b0" }
		Repeater {
			model: 18
			Rectangle { x: index * 50; y: 0; width: 1; height: scene.height; color: "#33ffffff" }
		}
	}

	// liquid card, CPU face: a QQuickPaintedItem that works on every backend
	Glass {
		objectName: "cpuCard"
		visible: !scene.useGpu
		x: 60; y: 90; width: 380; height: 210; radius: 28
		style: ({style: "liquid", look: "thin", tint: "#0b1030", "tint-amount": 0.25, blur: 0.01})
		backdropItem: backdrop
		Text { x: 28; y: 32; text: "Glass (CPU)"; color: "#ffffff"; font.pixelSize: 26; font.bold: true }
		Text { x: 28; y: 80; text: "a painted item over a snapshot of the backdrop"; color: "#e0ffffff"; font.pixelSize: 15 }
	}

	// liquid card, GPU path: a ShaderEffect refracting the live backdrop item
	GlassEffect {
		objectName: "gpuCard"
		visible: scene.useGpu
		x: 60; y: 90; width: 380; height: 210; radius: 28
		style: "liquid"; tint: "#0b1030"; tintAmount: 0.25; blur: 0.01
		backdropItem: backdrop
		Text { x: 28; y: 32; text: "GlassEffect (GPU)"; color: "#ffffff"; font.pixelSize: 26; font.bold: true }
		Text { x: 28; y: 80; text: "a ShaderEffect over the live backdrop item"; color: "#e0ffffff"; font.pixelSize: 15 }
	}

	// frost pill, CPU and GPU versions
	Glass {
		objectName: "cpuPill"
		visible: !scene.useGpu
		x: 500; y: 370; width: 330; height: 96; radius: 48
		style: ({style: "frost", tint: "#101840", "tint-amount": 0.35, blur: 0.12})
		backdropItem: backdrop
		Text { anchors.centerIn: parent; text: "frost  ·  Glass"; color: "#ffffff"; font.pixelSize: 18 }
	}
	GlassEffect {
		objectName: "gpuPill"
		visible: scene.useGpu
		x: 500; y: 370; width: 330; height: 96; radius: 48
		style: "frost"; tint: "#101840"; tintAmount: 0.35; blur: 0.12
		backdropItem: backdrop
		Text { anchors.centerIn: parent; text: "frost  ·  GlassEffect"; color: "#ffffff"; font.pixelSize: 18 }
	}
}
