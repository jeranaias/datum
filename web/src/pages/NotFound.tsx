import { Link } from "../router";
import { Empty } from "../components/ui";

export function NotFound() {
  return (
    <div className="page">
      <div className="card">
        <Empty title="No page here">
          The address does not match a Datum page. <Link to="/">Back to the dashboard</Link>
        </Empty>
      </div>
    </div>
  );
}
