export function ComingSoon({ title, children }: { title: string; children: string }) {
  return (
    <main className="view comingsoon">
      <h1>{title}</h1>
      <p>{children}</p>
    </main>
  );
}
