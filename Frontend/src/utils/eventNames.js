// Proctoring events in plain words.
const EVENT_NAMES = {
  phone_detected: 'Phone seen', multiple_faces: 'More than one person', multiple_faces_detected: 'More than one person',
  no_face: 'No face visible', no_face_detected: 'No face visible', looking_away: 'Looking away', tab_switch: 'Switched tab',
  fullscreen_exit: 'Left full screen', window_blur: 'Left the exam window', copy_paste: 'Copy or paste',
  devtools_opened: 'Developer tools opened', camera_blocked: 'Camera blocked', face_mismatch: 'Face does not match',
  teacher_snapshot: 'Snapshot by teacher',
}
export const eventName = (t) => EVENT_NAMES[t] || t.replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase())
