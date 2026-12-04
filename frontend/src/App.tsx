import { Layout } from "./components/Layout";
import { ErrorBox, Loading } from "./components/States";
import { AuthProvider, isStaffRole, useSession } from "./lib/auth";
import { Constraints } from "./views/Constraints";
import { Generate } from "./views/Generate";
import { ImportData } from "./views/ImportData";
import { Login } from "./views/Login";
import { Overview } from "./views/Overview";
import { ResourcePage } from "./views/ResourcePage";
import { Runs } from "./views/Runs";
import { Timetable } from "./views/Timetable";
import { Users } from "./views/Users";

export function App({ pathname }: { pathname?: string }) {
  const session = useSession();

  if (session.error) {
    return (
      <div className="login-page">
        <ErrorBox error={session.error} />
      </div>
    );
  }
  if (session.data === undefined) {
    return (
      <div className="login-page">
        <Loading />
      </div>
    );
  }
  if (session.data === null) return <Login />;

  const user = session.data;
  const staff = isStaffRole(user.role);
  const currentPath = pathname ?? (typeof window === "undefined" ? "/" : window.location.pathname);
  const screen = currentPath.split("/").filter(Boolean);
  let content = staff ? <Overview /> : <Timetable />;
  if (staff) {
    if (screen[0] === "import" && user.role === "ADMIN" && user.school_id == null) content = <ImportData />;
    else if (screen[0] === "generate") content = <Generate />;
    else if (screen[0] === "runs") content = <Runs />;
    else if (screen[0] === "timetable") content = <Timetable />;
    else if (screen[0] === "constraints") content = <Constraints />;
    else if (screen[0] === "users" && user.role === "ADMIN") content = <Users />;
    else if (screen[0] === "data" && screen[1]) content = <ResourcePage />;
  } else if (screen[0] === "timetable") {
    content = <Timetable />;
  }

  return (
    <AuthProvider user={user}>
      <Layout>{content}</Layout>
    </AuthProvider>
  );
}
