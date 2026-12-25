import TraceForm from "./TraceForm.jsx";

// Stand-in: the Overview builder replaces this file.
export default function Landing({ form, cases, realCase, onSample }) {
  return (
    <div className="page">
      <h1>Follow stolen Ethereum from one wallet, transaction by transaction.</h1>
      <TraceForm {...form} />
      <button type="button" className="btn" onClick={() => onSample(realCase.id)}>Open a real case</button>
      <ul>{cases.map((c) => <li key={c.id}><button type="button" className="text-btn" onClick={() => onSample(c.id)}>{c.name}</button></li>)}</ul>
    </div>
  );
}
