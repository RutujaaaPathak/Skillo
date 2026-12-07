import { Link } from 'react-router-dom';
import StudentLayout from '../../../components/StudentLayout.jsx';
import Icon from '../../../components/Icon.jsx';
import { CHECK_IN_MINUTES } from '../../../utils/examTiming.js';

const to = (path, text) => <Link to={path} className="font-bold text-secondary underline underline-offset-2">{text}</Link>;

// Keep these in step with what the exam pages do.
const SECTIONS = [
  {
    title: 'Before an exam',
    items: [
      ['How do I check that my computer works?', <>Run the {to('/student/device-test', 'device test')} a day or more before, on the computer and browser you will use. It is only a practice, and your teacher does not see it.</>],
      ['When can I start?', <>{to('/student/exams', 'My Exams')} shows when each exam opens, the latest you can start and when it closes. You can do the security check from {CHECK_IN_MINUTES} minutes before it opens, then wait for the countdown.</>],
      ['It says "Profile required". What do I do?', <>Fill in the missing details in {to('/student/profile', 'My Profile')}. The exam button then works.</>],
      ['My camera or microphone is blocked', <>Click the icon beside the web address, allow the camera and microphone for this site, then reload the page. Close other apps that may be using them, such as video calls.</>],
    ],
  },
  {
    title: 'During an exam',
    items: [
      ['My internet dropped', <>Keep working. Your answers are saved on this computer and sent when you are back online. The top of the exam screen shows whether they are saved.</>],
      ['The browser or computer closed', <>Open Skillo again on the same computer and browser, go to {to('/student/exams', 'My Exams')} and choose Continue exam. The timer keeps running while you are away, so come back quickly.</>],
      ['What counts as a violation?', <>Opening developer tools, a phone or another person on camera, or your face being out of view for too long, if your exam checks for them. At 5 violations the exam is submitted for you. Some exams also limit how often you can leave the exam window. The instructions page shows the rules for your exam.</>],
      ['A question is unclear, or something is broken', <>Choose Ask the teacher above the question. The answer shows on your exam screen. Your timer keeps running, so carry on while you wait.</>],
      ['The text is too small', <>Use the A− and A+ buttons above the question. Your choice is remembered on this computer.</>],
    ],
  },
  {
    title: 'After an exam',
    items: [
      ['Where is my result?', <>Under {to('/student/exams?tab=past', 'Past in My Exams')}, once your teacher releases it. If written answers are still being marked, the score may change.</>],
      ['Can I see the right answers?', <>Open the exam result. Your teacher decides for each exam whether you can look through your answers.</>],
      ['I missed an exam, or my mark looks wrong', <>Talk to your teacher. Only they can give you another chance or change a mark.</>],
      ['How can I get better at a weak topic?', <>Use {to('/student/practice', 'Practice')}. It shows your weakest topics first and does not count towards your marks.</>],
    ],
  },
  {
    title: 'Your account',
    items: [
      ['I forgot my password', <>Choose Forgot access? on the sign-in page to get a reset link by email. If it does not arrive, ask your teacher or school office.</>],
      ['Someone else may have used my account', <>Look at the active sessions and login history in {to('/student/settings', 'Settings')}, sign out any you do not know, and reset your password.</>],
    ],
  },
];

export default function Help() {
  return (
    <StudentLayout title="Help">
      <div className="p-gutter max-w-3xl mx-auto">
        <h1 className="text-headline-md font-bold text-primary">Help</h1>
        <p className="text-on-surface-variant mb-lg">Choose a question to see the answer. If yours is not here, ask your teacher.</p>
        {SECTIONS.map((s) => (
          <section key={s.title} className="mb-lg">
            <h2 className="text-headline-sm font-bold text-primary mb-sm">{s.title}</h2>
            <div className="bg-surface-container-lowest border border-outline-variant rounded-xl divide-y divide-outline-variant overflow-hidden">
              {s.items.map(([question, answer]) => (
                <details key={question} className="group">
                  <summary className="p-md flex items-center justify-between gap-md font-bold cursor-pointer list-none [&::-webkit-details-marker]:hidden hover:bg-surface-container-low focus-visible:outline-2 focus-visible:outline-secondary focus-visible:outline-offset-[-2px]">
                    {question}
                    <Icon name="expand_more" className="shrink-0 text-on-surface-variant group-open:rotate-180" />
                  </summary>
                  <p className="px-md pb-md text-on-surface-variant">{answer}</p>
                </details>
              ))}
            </div>
          </section>
        ))}
      </div>
    </StudentLayout>
  );
}
