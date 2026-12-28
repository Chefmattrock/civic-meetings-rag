import Image from "next/image";
import { HeroSearchForm } from "./HeroSearchForm";
import { DemoAnswerCard } from "./DemoAnswerCard";
import styles from "./Hero.module.css";

export function Hero() {
  return (
    <section className={styles.hero}>
      <div className={styles.inner}>
        <div className={styles.flow}>
          {/* Must precede the copy: it is floated on wide screens so the copy
              wraps along its outline. See Hero.module.css. */}
          <div className={styles.art} aria-hidden="true">
            <Image
              src="/illustrations/city-hall-hero-sky-fix2.png"
              alt=""
              width={1672}
              height={941}
              priority
              sizes="(min-width: 1152px) 76vw, 100vw"
              className={styles.artImage}
            />
          </div>

          <h1 className={`${styles.title} font-extrabold text-brand-navy`}>
            Ask your local government meetings{" "}
            <span className="relative inline-block text-brand-blue">
              anything.
              <span
                className="absolute -bottom-1 left-0 h-1.5 w-full rounded-full bg-brand-green"
                aria-hidden="true"
              />
            </span>
          </h1>
          <p className={`${styles.lede} text-brand-muted`}>
            Civic Meetings searches transcribed city council and local government videos to
            deliver answers, quotes, and linked video evidence — so you can stay informed and
            engaged in your community.
          </p>
          <div className={styles.search}>
            <HeroSearchForm />
          </div>
        </div>

        <div className={styles.card}>
          <DemoAnswerCard />
        </div>
      </div>
    </section>
  );
}
